"""埋雷并发（seedtrial-bugfix-09）：两路抢「证锁互斥」，败阵占正式栏须红。

以子进程运行并发双请求脚本 race_st_b09_ls.py（真实 uvicorn + 双线程争用，
P6 压迫 120 轮 >110）。断言：
  - 落败会话仅留持锁争用痕（audit action='争用失败留痕'），持锁人不被撕裂；
  - 败阵 post_formal 全部被拒，certificates 正式区无败方新行（正式栏须红）。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "race_st_b09_ls.py"


def test_race_loser_never_occupies_formal_slot():
    venv_py = ROOT / ".venv" / "bin" / "python"
    py = str(venv_py) if venv_py.exists() else sys.executable
    proc = subprocess.run(
        [py, "-I", str(SCRIPT)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip().startswith("{")]
    assert lines, f"并发脚本未产出 JSON：\nSTDOUT={proc.stdout}\nSTDERR={proc.stderr}"
    summary = json.loads(lines[-1])

    assert summary["rounds"] > 110, "P6 压迫目标须大于 110 轮"
    # 败阵（非持锁人）不得在正式证表落任何行
    assert summary["unbacked_formal_certs"] == 0, "争用败方不得占正式栏"
    assert summary["formal_rows_total"] == summary["holder_formal_writes"], (
        "正式证行数只能来自持锁人，非持锁人写入即脏"
    )
    # 每一轮的非持锁会话都应被同事务拒绝（红），总数 = 轮数（每轮恰一路非持锁）
    assert summary["non_holder_blocks"] == summary["rounds"], "败阵正式发证须全数被拒（红）"
    # 真并发下败路先到/后到交错，凡发生争用落败必留痕，且不得出现持锁撕裂
    assert summary["contention_marks"] >= 1, "落败会话须留持锁争用痕"
    assert not summary["dirty_events"], f"出现持锁撕裂或败方脏写：{summary['dirty_events']}"
    assert not summary["bad_certs"], f"正式证缺锁痕背书：{summary['bad_certs']}"
    assert proc.returncode == 0
