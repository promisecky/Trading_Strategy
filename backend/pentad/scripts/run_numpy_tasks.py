#!/usr/bin/env python3
"""独立运行三个 NumPy 计算任务：宏观事实 / 每日排名 / 全天候日度。

用法:
    python scripts/run_numpy_tasks.py --task macro --start 2026-12-01 --end 2026-12-18
    python scripts/run_numpy_tasks.py --task rankings --start 2026-12-01 --end 2026-12-18
    python scripts/run_numpy_tasks.py --task allweather --start 2026-12-01 --end 2026-12-18 --reset
    python scripts/run_numpy_tasks.py --task all --start ... --end ...

只做本地计算与派生表写入，不联网；默认使用 PENTAD_HOME 对应数据库，也可用 --db 指定。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _run_macro(conn: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
    from pentad.finance.macro.numpy_task import run_macro_numpy

    return run_macro_numpy(conn, start=start, end=end)


def _run_rankings(conn: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
    from pentad.finance.rankings.numpy_tasks import run_rankings_numpy

    return run_rankings_numpy(conn, start, end)


def _run_allweather(
    conn: sqlite3.Connection, start: str, end: str, reset: bool
) -> dict[str, Any]:
    from pentad.finance.allweather.numpy_tasks import run_allweather_numpy

    return run_allweather_numpy(conn, start=start, end=end, reset=reset, verbose=False)


def main() -> None:
    from pentad.composition import ensure_schemas

    parser = argparse.ArgumentParser(description="运行宏观/每日排名/全天候 NumPy 计算任务")
    parser.add_argument("--task", choices=("macro", "rankings", "allweather", "all"), required=True)
    parser.add_argument("--start", default="2015-01-05")
    parser.add_argument("--end", default=None, help="默认取当前本地日线最新交易日")
    parser.add_argument("--db", type=Path, default=None, help="默认使用 PENTAD_HOME/dailyscope.db")
    parser.add_argument("--reset", action="store_true", help="全天候任务是否 reset 区间重放")
    args = parser.parse_args()
    if args.db is not None:
        conn = sqlite3.connect(args.db)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
    else:
        from pentad.core.db import get_conn

        conn = get_conn()
    ensure_schemas(conn)
    end = args.end
    if end is None:
        row = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
        end = str(row[0])[:10] if row and row[0] else None
    if end is None:
        raise SystemExit("数据库中没有可用交易日")
    output: dict[str, Any] = {"start": args.start, "end": end, "task": args.task}
    started = datetime.now()
    if args.task in ("macro", "all"):
        output["macro"] = _run_macro(conn, args.start, end)
    if args.task in ("rankings", "all"):
        output["rankings"] = _run_rankings(conn, args.start, end)
    if args.task in ("allweather", "all"):
        output["allweather"] = _run_allweather(conn, args.start, end, args.reset)
    output["elapsed_ms"] = int((datetime.now() - started).total_seconds() * 1000)
    print(json.dumps(output, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
