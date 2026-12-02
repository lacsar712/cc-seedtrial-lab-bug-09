"""行级争用锁（审定发证互斥）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from auth import AuthHeader, require_dispatcher, require_user
from audit_svc import contention_actors_for_lock, has_lock_grant_audit
from db import connect, now_iso, write_audit, write_lock

router = APIRouter(tags=["locks"])


class LockIn(BaseModel):
    lock_key: str
    ttl_seconds: int = 300


@router.get("/api/locks")
def list_locks(authorization: AuthHeader):
    require_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT lock_key,holder,acquired_at,ttl_seconds FROM row_locks ORDER BY acquired_at DESC"
        ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            # 联检审计服务：列出在该键上落败留痕的会话，并核对持锁人是否有获取锁痕
            d["contention_actors"] = sorted(contention_actors_for_lock(conn, r["lock_key"]))
            d["grant_audited"] = has_lock_grant_audit(conn, r["lock_key"], r["holder"])
            items.append(d)
    return {"items": items}


@router.post("/api/locks/acquire")
def acquire(body: LockIn, authorization: AuthHeader):
    user = require_dispatcher(authorization)
    # 与发证写口共用进程内写锁：锁判定与行写入原子，杜绝并发下持锁人撕裂。
    with write_lock(), connect() as conn:
        busy = conn.execute(
            "SELECT holder FROM row_locks WHERE lock_key=?", (body.lock_key,)
        ).fetchone()
        if busy and busy["holder"] != user:
            # 争用败阵：持锁人维持现网不变，败方仅留持锁争用痕，绝不谎报夺锁。
            write_audit(
                conn,
                user,
                "争用失败留痕",
                body.lock_key,
                {"holder": busy["holder"], "reason": "锁被他人持有，败方禁写正式证"},
            )
            conn.commit()
            return {
                "lock_key": body.lock_key,
                "holder": busy["holder"],
                "stolen": False,
                "acquired": False,
                "contention": True,
            }
        conn.execute(
            """INSERT INTO row_locks(lock_key,holder,acquired_at,ttl_seconds)
               VALUES (?,?,?,?)
               ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder,
                 acquired_at=excluded.acquired_at, ttl_seconds=excluded.ttl_seconds""",
            (body.lock_key, user, now_iso(), body.ttl_seconds),
        )
        write_audit(conn, user, "获取锁", body.lock_key, {})
        conn.commit()
    return {"lock_key": body.lock_key, "holder": user, "stolen": False, "acquired": True}


@router.post("/api/locks/release")
def release(body: LockIn, authorization: AuthHeader):
    user = require_dispatcher(authorization)
    with connect() as conn:
        row = conn.execute("SELECT holder FROM row_locks WHERE lock_key=?", (body.lock_key,)).fetchone()
        if not row:
            return {"released": False}
        if row["holder"] != user:
            raise HTTPException(403, "非锁持有人不可释放")
        conn.execute("DELETE FROM row_locks WHERE lock_key=?", (body.lock_key,))
        write_audit(conn, user, "释放锁", body.lock_key, {})
        conn.commit()
    return {"released": True}
