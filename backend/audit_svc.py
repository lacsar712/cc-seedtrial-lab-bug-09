"""审计与变更历史。"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Query

from auth import AuthHeader, require_user
from db import connect

router = APIRouter(tags=["audit"])

# 争用败方在审计中的留痕动作，与 locks_svc.acquire 写入端严格同源。
CONTENTION_ACTION = "争用失败留痕"


def contention_actors_for_lock(conn: sqlite3.Connection, lock_key: str) -> set[str]:
    """读取某把发证锁上留过争用痕的会话（败方只留痕、不持锁、不写正式）。"""
    rows = conn.execute(
        "SELECT DISTINCT actor FROM audit_logs WHERE action=? AND target=?",
        (CONTENTION_ACTION, lock_key),
    ).fetchall()
    return {r["actor"] for r in rows}


def has_lock_grant_audit(conn: sqlite3.Connection, lock_key: str, actor: str) -> bool:
    """核对某会话对该锁键是否存在服务端持锁获取痕（获取锁/升正迁移）。"""
    row = conn.execute(
        """SELECT 1 FROM audit_logs
           WHERE action='获取锁' AND target=? AND actor=? LIMIT 1""",
        (lock_key, actor),
    ).fetchone()
    return row is not None


@router.get("/api/audit/logs")
def audit_logs(
    authorization: AuthHeader,
    limit: int = Query(80, ge=1, le=300),
    action: str | None = None,
):
    require_user(authorization)
    clauses = ["1=1"]
    params: list = []
    if action:
        clauses.append("action=?")
        params.append(action)
    sql = "SELECT * FROM audit_logs WHERE " + " AND ".join(clauses) + " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"items": [dict(r) for r in rows]}


@router.get("/api/audit/history")
def change_history(authorization: AuthHeader, table: str | None = None, limit: int = 80):
    require_user(authorization)
    with connect() as conn:
        if table:
            rows = conn.execute(
                "SELECT * FROM change_history WHERE table_name=? ORDER BY id DESC LIMIT ?",
                (table, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM change_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
    return {"items": [dict(r) for r in rows]}
