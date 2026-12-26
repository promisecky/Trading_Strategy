"""从本地运行库导出预热种子（gzip CSV + manifest）到 backend/seed/。

用法:
    python scripts/build_seed.py [--src PATH] [--out DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pentad.application.seed import SEED_DIR, build


def main() -> None:
    parser = argparse.ArgumentParser(description="导出 Pentad 预热种子")
    parser.add_argument("--src", default=None, help="源 SQLite；默认使用 PENTAD_HOME/dailyscope.db")
    parser.add_argument("--out", default=str(SEED_DIR), help="输出目录")
    args = parser.parse_args()

    if args.src:
        src = Path(args.src)
    else:
        from pentad.core.config import DB_PATH

        src = DB_PATH

    info = build(src, Path(args.out))
    print(
        f"cutoff={info['cutoff']} tables={len(info['tables'])} "
        f"rows={info['total_rows']} -> {args.out}"
    )


if __name__ == "__main__":
    main()
