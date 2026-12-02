"""埋雷甲（seedtrial-bugfix-09）：争用败方无锁仍写正式证。

复现主链路缺陷：两个调度会话抢同一把「证锁互斥」占位键，落败会话
未持有 row_locks 中的锁痕，却仍能调用 /api/certificates/post_formal
在 certificates 表插入 cert_kind='formal' 的新行。

甲路径要求：持锁核验与正式证插入同事务，无锁痕则事务失败、正式证表无新行。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from auth import issue_token  # noqa: E402
from db import connect, sha_password  # noqa: E402

LOCK_MUTEX = "证锁互斥"
WINNER = "dispatcher"
LOSER = "dispatcher_b09"


@pytest.fixture()
def two_dispatchers(client):
    """两名同权调度员：既有的 dispatcher 与新增的 dispatcher_b09。审定口令维持现网。"""
    with connect() as conn:
        conn.execute(
            "INSERT INTO users(username,password_hash,display_name,role) VALUES (?,?,?,?)",
            (LOSER, sha_password("seedtrial"), "争用败方调度员", "dispatcher"),
        )
        conn.commit()
    headers = {
        WINNER: {"Authorization": f"Bearer {issue_token(WINNER, 'dispatcher')}"},
        LOSER: {"Authorization": f"Bearer {issue_token(LOSER, 'dispatcher')}"},
    }
    return headers


def _sealed_rice(client, headers):
    seasons = client.get("/api/trials/seasons", headers=headers).json()["items"]
    season = next(s for s in seasons if s["code"] == "SQ-2025A")
    varieties = client.get("/api/trials/varieties", headers=headers).json()["items"]
    rice = next(v for v in varieties if v["code"] == "VN-RY-01")
    up = client.post(
        "/api/dus/reviews",
        headers=headers,
        json={
            "season_id": season["id"],
            "variety_id": rice["id"],
            "specificity": 0.9,
            "uniformity": 0.88,
            "stability": 0.82,
        },
    )
    assert up.status_code == 200
    seal = client.post(f"/api/dus/{up.json()['id']}/seal", headers=headers)
    assert seal.status_code == 200
    return season["id"], rice["id"]


def _formal_count(season_id: int, variety_id: int) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) c FROM certificates "
            "WHERE season_id=? AND variety_id=? AND cert_kind='formal'",
            (season_id, variety_id),
        ).fetchone()["c"]


def test_loser_without_lock_cannot_insert_formal_cert(client, two_dispatchers):
    """败方无锁痕：post_formal 必须同事务失败，certificates 正式区零增。"""
    winner_h = two_dispatchers[WINNER]
    loser_h = two_dispatchers[LOSER]
    season_id, variety_id = _sealed_rice(client, winner_h)
    lock_key = f"cert:{season_id}:{variety_id}:{LOCK_MUTEX}"

    # 胜方先持证
    won = client.post(
        "/api/locks/acquire", headers=winner_h, json={"lock_key": lock_key, "ttl_seconds": 300}
    )
    assert won.status_code == 200
    assert won.json()["holder"] == WINNER

    # 败方同键争用：只应留下争用痕，持锁人不得被改写为败方
    lost = client.post(
        "/api/locks/acquire", headers=loser_h, json={"lock_key": lock_key, "ttl_seconds": 300}
    )
    assert lost.status_code == 200
    assert lost.json().get("stolen") is not True
    assert lost.json()["holder"] == WINNER
    with connect() as conn:
        holder = conn.execute(
            "SELECT holder FROM row_locks WHERE lock_key=?", (lock_key,)
        ).fetchone()["holder"]
    assert holder == WINNER, "争用败方不得撕裂持锁人"

    before = _formal_count(season_id, variety_id)

    # 败方无锁仍尝试正式发证：甲路径应在同事务拒绝，正式证表不增行
    blocked = client.post(
        "/api/certificates/post_formal",
        headers=loser_h,
        json={"season_id": season_id, "variety_id": variety_id, "conclusion": "败方抢写正式证"},
    )
    assert blocked.status_code == 409, f"败方无锁写正式证应被拒，实得 {blocked.status_code}"

    after = _formal_count(season_id, variety_id)
    assert after == before, "败方无锁痕时正式证表不得出现新行"

    # 持锁胜方同事务核验通过，允许正式发证且正式区恰好增一行
    ok = client.post(
        "/api/certificates/post_formal",
        headers=winner_h,
        json={"season_id": season_id, "variety_id": variety_id, "conclusion": "持锁正式发证"},
    )
    assert ok.status_code == 200
    assert _formal_count(season_id, variety_id) == before + 1
