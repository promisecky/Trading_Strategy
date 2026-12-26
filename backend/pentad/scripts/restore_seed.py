"""把 backend/seed 装入当前 PENTAD_HOME 的数据库。

用法:
    python scripts/restore_seed.py [--seed-dir DIR]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pentad.application.seed import SEED_DIR, SeedStore
from pentad.composition import ensure_schemas
from pentad.core.config import DB_PATH
from pentad.core.db import get_conn


def main() -> None:
    parser = argparse.ArgumentParser(description="还原 Pentad 预热种子")
    parser.add_argument("--seed-dir", default=str(SEED_DIR))
    args = parser.parse_args()

    seed_dir = Path(args.seed_dir)
    ensure_schemas()
    result = SeedStore(seed_dir).restore(get_conn())
    print(f"db={DB_PATH} seed={seed_dir}")
    print(result)


if __name__ == "__main__":
    main()
