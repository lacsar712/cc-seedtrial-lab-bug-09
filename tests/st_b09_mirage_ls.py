"""埋雷乙（seedtrial-bugfix-09）：审定总览把败方写入映成有效正式的假绿。

报表/总览服务（独立于发证写口）不得把「无持锁痕背书的正式证」计成口径已齐
的绿色。当前 paint_09.lamp 恒返回 aligned=True、chip='口径已齐'，即假绿。

本测试直接落一条没有任何持锁痕背书的 formal 行（模拟败方脏写），要求总览
锁证互斥灯显红（aligned=False 且给出失背书计数），干净状态才允许显绿。
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from db import connect, now_iso  # noqa: E402

LOCK_MUTEX = "证锁互斥"


def _seed_sealed_rice(client, auth):
    seasons = client.get("/api/trials/seasons", headers=auth).json()["items"]
    season = next(s for s in seasons if s["code"] == "SQ-2025A")
    varieties = client.get("/api/trials/varieties", headers=auth).json()["items"]
    rice = next(v for v in varieties if v["code"] == "VN-RY-02")
    up = client.post(
        "/api/dus/reviews",
        headers=auth,
        json={
            "season_id": season["id"],
            "variety_id": rice["id"],
            "specificity": 0.91,
            "uniformity": 0.86,
            "stability": 0.8,
        },
    )
    assert up.status_code == 200
    seal = client.post(f"/api/dus/{up.json()['id']}/seal", headers=auth)
    assert seal.status_code == 200
    sealed = client.get("/api/dus", headers=auth).json()["items"]
    dus_id = next(
        d["id"] for d in sealed if d["season_id"] == season["id"] and d["variety_id"] == rice["id"]
    )
    return season["id"], rice["id"], dus_id


def _insert_unbacked_formal(season_id, variety_id, dus_id, actor):
    """直接落一条无持锁痕背书的正式证（模拟争用败方脏写）。"""
    with connect() as conn:
        conn.execute(
            """INSERT INTO certificates(season_id,variety_id,dus_id,cert_no,cert_kind,
               conclusion,created_at,created_by)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                season_id,
                variety_id,
                dus_id,
                f"CERT-{season_id}-MIRAGE",
                "formal",
                "败方脏写无锁痕",
                now_iso(),
                actor,
            ),
        )
        conn.commit()


def test_overview_flags_unbacked_formal_as_red_not_green(client, auth):
    season_id, variety_id, dus_id = _seed_sealed_rice(client, auth)

    # 干净基线：没有 formal，锁证互斥灯应允许显绿
    clean = client.get("/api/dashboard/overview", headers=auth).json()
    lamp = clean["paint_chip"]
    assert lamp["unbacked_formal"] == 0
    assert lamp["aligned"] is True

    # 落入无持锁痕背书的败方 formal：总览不得再映成「口径已齐」假绿
    _insert_unbacked_formal(season_id, variety_id, dus_id, "dispatcher_b09")
    dirty = client.get("/api/dashboard/overview", headers=auth).json()
    dirty_lamp = dirty["paint_chip"]
    assert dirty_lamp["unbacked_formal"] >= 1, "总览须数出无锁痕背书的正式证"
    assert dirty_lamp["aligned"] is False, "败方脏写不得在审定总览映成有效正式假绿"
    assert dirty_lamp["chip"] != "口径已齐"

    # 补一笔与该正式证开立人、同键匹配的持锁获取痕后，灯应回到绿
    lock_key = f"cert:{season_id}:{variety_id}:{LOCK_MUTEX}"
    with connect() as conn:
        conn.execute(
            """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
               VALUES (?,?,?,?)""",
            (lock_key, "dispatcher_b09", now_iso(), 300),
        )
        conn.commit()
    healed = client.get("/api/dashboard/overview", headers=auth).json()["paint_chip"]
    assert healed["unbacked_formal"] == 0
    assert healed["aligned"] is True
    assert healed["chip"] == "口径已齐"
