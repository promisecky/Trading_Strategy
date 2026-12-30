#!/usr/bin/env python3
"""ETF 原始数据与派生口径自检（只读）。

用法:
    python scripts/check_etf_data.py [--db PATH] [--limit 10] [--no-theme]

输出 JSON 报告；存在 warning/error 时退出码为 1，便于运维脚本/定时任务检查。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

def main() -> None:
    from pentad.core.config import DB_PATH
    from pentad.finance.quality.inspection import run_self_check, suggest_repair_plan

    parser = argparse.ArgumentParser(description="ETF 原始数据与派生口径自检")
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--no-theme", action="store_true", help="跳过主题份额增长全历史复算")
    args = parser.parse_args()
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        report = run_self_check(
            conn,
            limit=args.limit,
            include_theme_growth=not args.no_theme,
        )
    finally:
        conn.close()
    output = {**report.to_dict(), "repair_plan": suggest_repair_plan(report)}
    print(json.dumps(output, ensure_ascii=False, indent=2))
    if not report.ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
