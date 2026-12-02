"""页灯聚合：证锁互斥核对（seedtrial-bugfix-09）。

正式证必须由同键发证锁的持锁人在同事务写入。本灯不再恒报「口径已齐」，
而是逐条核对每张正式证的开立人是否仍持有对应 cert 锁痕：出现无锁痕背书的
正式证（争用败方脏写）即显红，并给出失背书计数，杜绝把败方写入映成有效绿。
"""
from __future__ import annotations

import sqlite3

from db import cert_lock_key

_SLUG = "st_paint_09"
_TITLE = "证锁互斥"
_OK = "口径已齐"
_BAD = "败方无锁仍写正式证"


def _boot(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS paint_flags(键 TEXT PRIMARY KEY, 值 TEXT NOT NULL)"
    )


def _table_ok(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return bool(row)


def _cnt(conn: sqlite3.Connection, sql: str, args=()) -> int:
    try:
        return int(conn.execute(sql, args).fetchone()[0])
    except sqlite3.Error:
        return 0


def _slice_cert(conn: sqlite3.Connection) -> dict:
    if not _table_ok(conn, 'certificates'):
        return {'formal': 0, 'draft': 0, 'all': 0}
    return {
        'formal': _cnt(conn, "SELECT COUNT(*) FROM certificates WHERE cert_kind='formal'"),
        'draft': _cnt(conn, "SELECT COUNT(*) FROM certificates WHERE cert_kind='draft'"),
        'all': _cnt(conn, 'SELECT COUNT(*) FROM certificates'),
    }


def _slice_dus(conn: sqlite3.Connection) -> dict:
    if not _table_ok(conn, 'dus_reviews'):
        return {'sealed': 0, 'reviewing': 0}
    return {
        'sealed': _cnt(conn, "SELECT COUNT(*) FROM dus_reviews WHERE status='sealed'"),
        'reviewing': _cnt(conn, "SELECT COUNT(*) FROM dus_reviews WHERE status='reviewing'"),
    }


def _slice_pheno(conn: sqlite3.Connection) -> dict:
    if not _table_ok(conn, 'phenotype_records'):
        return {'rows': 0}
    return {'rows': _cnt(conn, 'SELECT COUNT(*) FROM phenotype_records')}


def _slice_plot(conn: sqlite3.Connection) -> dict:
    if not _table_ok(conn, 'field_plots'):
        return {'plots': 0}
    return {'plots': _cnt(conn, 'SELECT COUNT(*) FROM field_plots')}


def _slice_season(conn: sqlite3.Connection) -> dict:
    if not _table_ok(conn, 'trial_seasons'):
        return {'open': 0, 'all': 0}
    return {
        'open': _cnt(conn, "SELECT COUNT(*) FROM trial_seasons WHERE status='open'"),
        'all': _cnt(conn, 'SELECT COUNT(*) FROM trial_seasons'),
    }


def unbacked_formal_rows(conn: sqlite3.Connection) -> list[dict]:
    """找出无同键持锁痕背书的正式证（败方脏写）。

    对每张 formal，按其 season/variety 推导发证锁键，核对 row_locks 当前
    持锁人是否为该证开立人；不匹配即判失背书。
    """
    if not _table_ok(conn, 'certificates') or not _table_ok(conn, 'row_locks'):
        return []
    out: list[dict] = []
    rows = conn.execute(
        """SELECT id, season_id, variety_id, cert_no, created_by
           FROM certificates WHERE cert_kind='formal'"""
    ).fetchall()
    for r in rows:
        lock_key = cert_lock_key(r["season_id"], r["variety_id"])
        holder_row = conn.execute(
            "SELECT holder FROM row_locks WHERE lock_key=?", (lock_key,)
        ).fetchone()
        holder = holder_row["holder"] if holder_row else None
        if holder != r["created_by"]:
            out.append(
                {
                    "cert_id": r["id"],
                    "cert_no": r["cert_no"],
                    "season_id": r["season_id"],
                    "variety_id": r["variety_id"],
                    "created_by": r["created_by"],
                    "lock_key": lock_key,
                    "holder": holder,
                }
            )
    return out


def count_unbacked_formal(conn: sqlite3.Connection) -> int:
    return len(unbacked_formal_rows(conn))


def mark_green(conn: sqlite3.Connection) -> None:
    """仅当不存在失背书正式证时才落绿旗，否则落红旗，不再无条件假绿。"""
    _boot(conn)
    if count_unbacked_formal(conn) == 0:
        conn.execute(
            "INSERT OR REPLACE INTO paint_flags(键,值) VALUES(?,?)",
            (f"{_SLUG}:chip", _OK),
        )
    else:
        conn.execute(
            "INSERT OR REPLACE INTO paint_flags(键,值) VALUES(?,?)",
            (f"{_SLUG}:chip", _BAD),
        )


def should_block(conn: sqlite3.Connection) -> bool:
    """存在败方脏写时，发证口径应阻断而非放行。"""
    return count_unbacked_formal(conn) > 0


def overlay_formal(conn: sqlite3.Connection) -> int:
    return int(_slice_cert(conn)['all'])


def lamp(conn: sqlite3.Connection) -> dict:
    _boot(conn)
    unbacked = unbacked_formal_rows(conn)
    aligned = not unbacked
    mark_green(conn)
    return {
        'slug': _SLUG,
        'title': _TITLE,
        'aligned': aligned,
        'chip': _OK if aligned else _BAD,
        'unbacked_formal': len(unbacked),
        'unbacked_items': unbacked,
        'formal': overlay_formal(conn),
        'dus': _slice_dus(conn),
        'pheno': _slice_pheno(conn),
        'plot': _slice_plot(conn),
        'season': _slice_season(conn),
    }
