"""并发双请求脚本（seedtrial-bugfix-09）：两路调度会话同键争「证锁互斥」。

在独立进程内起真实 uvicorn 服务，每轮用两个线程（两个调度会话）在屏障处
同时抢同一把发证互斥锁，随后两路各自尝试正式发证。正确行为（甲路径）：
  - 每一路 acquire 返回的 holder 必须等于 row_locks 真实持锁人，绝不撕裂、
    绝不向败方谎报 stolen=True；
  - 只有真实持锁人那一路 post_formal 成功，另一路被同事务拒绝（409）；
  - 任何一轮 formal 增量至多 1，且开立人必须是该键当前持锁人；
  - 落败会话只留「争用失败留痕」，正式证表永不出现败方（非持锁人）新行。

真并发下谁先持锁是随机的，故判据全部以 row_locks 实际持锁人为准，不预设胜方。
P6 压迫：默认 120 轮（>110），可用环境变量 ST_B09_ROUNDS 调整。
脚本以 JSON 打印结果，退出码非 0 表示发现败方脏写或持锁撕裂。
"""
from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

ROUNDS = int(os.environ.get("ST_B09_ROUNDS", "120"))
ALICE = "dispatcher"
BOB = "dispatcher_b09"
SESSIONS = (ALICE, BOB)
LOCK_MUTEX = "证锁互斥"


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main() -> int:
    import httpx
    import uvicorn

    tmpdir = tempfile.mkdtemp(prefix="st_b09_race_")
    db_path = Path(tmpdir) / "race.db"
    os.environ["SEEDTRIAL_DB"] = str(db_path)
    os.environ["SEEDTRIAL_STATIC"] = str(ROOT / "frontend")

    import db as dbmod  # noqa: E402

    dbmod.DB_PATH = db_path
    dbmod.init_db(force=True)
    with dbmod.connect() as conn:
        from auth import issue_token  # noqa: E402

        conn.execute(
            "INSERT INTO users(username,password_hash,display_name,role) VALUES (?,?,?,?)",
            (BOB, dbmod.sha_password("seedtrial"), "争用败方调度员", "dispatcher"),
        )
        conn.commit()
        season = conn.execute("SELECT id FROM trial_seasons WHERE code='SQ-2025A'").fetchone()
        rice = conn.execute("SELECT id FROM varieties WHERE code='VN-RY-01'").fetchone()
        season_id, variety_id = season["id"], rice["id"]

    import app as appmod  # noqa: E402

    port = _free_port()
    config = uvicorn.Config(appmod.app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()

    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            if httpx.get(base + "/api/health", timeout=2).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        print(json.dumps({"ok": False, "error": "server did not start"}))
        return 2

    tokens = {
        ALICE: {"Authorization": f"Bearer {issue_token(ALICE, 'dispatcher')}"},
        BOB: {"Authorization": f"Bearer {issue_token(BOB, 'dispatcher')}"},
    }

    with httpx.Client(base_url=base, timeout=10) as client:
        up = client.post(
            "/api/dus/reviews",
            headers=tokens[ALICE],
            json={
                "season_id": season_id,
                "variety_id": variety_id,
                "specificity": 0.9,
                "uniformity": 0.88,
                "stability": 0.82,
            },
        )
        up.raise_for_status()
        client.post(f"/api/dus/{up.json()['id']}/seal", headers=tokens[ALICE]).raise_for_status()

    records: list = []
    rec_lock = threading.Lock()

    def session_round(idx: int, user: str, barrier: threading.Barrier) -> None:
        # 证锁互斥按「季+品种」一把固定键；两轮并发同键争用，与写口核验键完全一致
        lock_key = f"cert:{season_id}:{variety_id}:{LOCK_MUTEX}"
        with httpx.Client(base_url=base, timeout=10) as client:
            barrier.wait()  # 两路会话同时发起，制造真争用
            acq_r = client.post(
                "/api/locks/acquire",
                headers=tokens[user],
                json={"lock_key": lock_key, "ttl_seconds": 300},
            )
            acq = acq_r.json() if acq_r.status_code == 200 else {"status": acq_r.status_code}
            post_r = client.post(
                "/api/certificates/post_formal",
                headers=tokens[user],
                json={"season_id": season_id, "variety_id": variety_id, "conclusion": f"{user}-r{idx}"},
            )
            with rec_lock:
                records.append(
                    {
                        "round": idx,
                        "user": user,
                        "lock_key": lock_key,
                        "acquire": acq,
                        "post_status": post_r.status_code,
                    }
                )

    for i in range(ROUNDS):
        barrier = threading.Barrier(2)
        threads = [
            threading.Thread(target=session_round, args=(i, user, barrier)) for user in SESSIONS
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    dirty: list = []
    holder_writes = 0
    non_holder_blocks = 0
    with dbmod.connect() as conn:
        for i in range(ROUNDS):
            pair = [r for r in records if r["round"] == i]
            lock_key = pair[0]["lock_key"]
            real_holder = conn.execute(
                "SELECT holder FROM row_locks WHERE lock_key=?", (lock_key,)
            ).fetchone()
            real_holder = real_holder["holder"] if real_holder else None
            # 1) 每个会话回报的 holder 必须与真实持锁人一致，且败方不得 stolen
            for r in pair:
                if r["acquire"].get("holder") != real_holder:
                    dirty.append(("holder_tear", i, r["user"], r["acquire"].get("holder"), real_holder))
                if r["user"] != real_holder and r["acquire"].get("stolen") is True:
                    dirty.append(("loser_stolen", i, r["user"]))
            # 2) 仅真实持锁人可 200 正式写，其余必须 409
            for r in pair:
                if r["user"] == real_holder:
                    if r["post_status"] == 200:
                        holder_writes += 1
                    else:
                        dirty.append(("holder_blocked", i, r["user"], r["post_status"]))
                else:
                    if r["post_status"] == 200:
                        dirty.append(("loser_formal_dirty", i, r["user"]))
                    else:
                        non_holder_blocks += 1

        formal_total = conn.execute(
            "SELECT COUNT(*) c FROM certificates WHERE cert_kind='formal'"
        ).fetchone()["c"]
        contention_marks = conn.execute(
            "SELECT COUNT(*) c FROM audit_logs WHERE action='争用失败留痕'"
        ).fetchone()["c"]

    # 按「正式证开立人 ∈ 同键持锁人集合」复核每张正式证都有锁痕背书
    bad_certs: list = []
    with dbmod.connect() as conn:
        for r in conn.execute(
            "SELECT id,season_id,variety_id,created_by,cert_no FROM certificates WHERE cert_kind='formal'"
        ).fetchall():
            lk = f"cert:{r['season_id']}:{r['variety_id']}:{LOCK_MUTEX}"
            holders = {
                x["holder"]
                for x in conn.execute(
                    "SELECT holder FROM row_locks WHERE lock_key=?",
                    (lk,),
                ).fetchall()
            }
            if r["created_by"] not in holders:
                bad_certs.append({"cert_id": r["id"], "created_by": r["created_by"], "holders": sorted(holders)})

    summary = {
        "ok": not dirty and not bad_certs and formal_total == holder_writes,
        "rounds": ROUNDS,
        "holder_formal_writes": holder_writes,
        "non_holder_blocks": non_holder_blocks,
        "formal_rows_total": formal_total,
        "unbacked_formal_certs": len(bad_certs),
        "contention_marks": contention_marks,
        "dirty_events": dirty[:10],
        "bad_certs": bad_certs[:10],
    }
    print(json.dumps(summary, ensure_ascii=False))
    server.should_exit = True
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
