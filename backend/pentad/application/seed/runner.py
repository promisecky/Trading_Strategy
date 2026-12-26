"""预热种子：把当前数据库导出为 gzip CSV，空库重建时快速还原。

种子只保留可复现的源数据：ETF 清单、分类下拉元数据/板块关联/行业暴露、ETF 原始行情/份额/
复权事件/份额跳变甄别、交易日历与指数。宏观事实、拆分事实、每日排名、全天候日度等派生表
全部不进入种子，由本地 NumPy 任务从源数据重建。运行时快照表（today_*、fact_macro_intraday、
ops_task_run）与审计日志 etf_data_change 也不进入种子。

恢复后由 `RebuildAllData` 只补种子截止日之后的增量；不要重新拉取全历史。
"""

from __future__ import annotations

import base64
import csv
import gzip
import json
import sqlite3
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

SEED_FORMAT = 2
SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
BATCH_ROWS = 5000
# CSV 里必须区分 NULL 与空字符串：旧数据有 NOT NULL 的 TEXT 列写入了 ""。
NULL_MARKER = "\\N"
# 建表时会自动写入默认行的表：全新库恢复种子时允许用种子内容替换这些默认行。
AUTO_SEEDED_TABLES = frozenset(
    {
        "app_meta",
        "etf_category_option",
        "etf_industry_option",
        "etf_board_option",
        "etf_board_industry_link",
    }
)
RowReport = Callable[[str, int, int], None]

# 依赖顺序：基础清单 → 行情 → 衍生事实。恢复时按此顺序写。
SEED_TABLES: tuple[str, ...] = (
    "app_meta",
    "etfs",
    "etf_category_option",
    "etf_industry_option",
    "etf_board_option",
    "etf_board_industry_link",
    "etf_category",
    "etf_industry_exposure",
    "trade_calendar",
    "indices",
    "etf_daily",
    "etf_shares",
    "etf_share_scale",
    "etf_adjust_event",
    "etf_adjust_state",
    "index_daily",
)

# 只有这些表按种子截止日截断；etfs/calendar/adjust_state 等清单需要完整保留。
DATE_COLUMNS: dict[str, str] = {
    "etf_daily": "date",
    "etf_shares": "date",
    "etf_share_scale": "date",
    "etf_adjust_event": "ex_date",
    "index_daily": "date",
}


def _quote_columns(columns: Iterable[str]) -> str:
    return ", ".join(f'"{column}"' for column in columns)


def _table_columns(conn: sqlite3.Connection, table: str) -> tuple[list[str], dict[str, str]]:
    rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    if not rows:
        raise ValueError(f"源数据库缺少表 {table}")
    columns = [str(row[1]) for row in rows]
    types = {str(row[1]): str(row[2] or "") for row in rows}
    return columns, types


def _has_rows(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(f'SELECT 1 FROM "{table}" LIMIT 1').fetchone() is not None


def _file_name(table: str) -> str:
    return f"{table}.csv.gz"


def _safe_file(seed_dir: Path, name: str) -> Path:
    path = seed_dir / name
    if path.name != name or path.parent != seed_dir:
        raise ValueError(f"非法的种子文件名: {name}")
    return path


def _convert(raw: str, decl: str) -> Any:
    if raw == NULL_MARKER:
        return None
    upper = decl.upper()
    if "BLOB" in upper:
        return base64.b64decode(raw.encode("ascii")) if raw else b""
    if "INT" in upper:
        return int(raw) if raw else None
    if any(token in upper for token in ("REAL", "FLOA", "DOUB", "NUMERIC", "DECIMAL")):
        return float(raw) if raw else None
    return raw


def _cell(value: Any) -> Any:
    if value is None:
        return NULL_MARKER
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    return value


def _date_where(table: str, cutoff: str) -> tuple[str, tuple[str, ...]]:
    column = DATE_COLUMNS.get(table)
    if column is None:
        return "", ()
    return f' WHERE "{column}" <= ?', (cutoff,)


def build(src: str | Path, out_dir: str | Path = SEED_DIR) -> dict[str, Any]:
    """从已有 SQLite 导出种子；返回 manifest。"""
    src_path = Path(src)
    if not src_path.is_file():
        raise FileNotFoundError(f"源数据库不存在: {src_path}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.csv.gz"):
        old.unlink()

    src_conn = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    try:
        cutoff_row = src_conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()
        cutoff = str(cutoff_row[0])[:10] if cutoff_row and cutoff_row[0] else None
        if not cutoff:
            raise ValueError("源数据库没有 etf_daily，无法确定种子截止日")
        tables: dict[str, Any] = {}
        for table in SEED_TABLES:
            columns, types = _table_columns(src_conn, table)
            where, params = _date_where(table, cutoff)
            file_name = _file_name(table)
            path = out / file_name
            rows = 0
            with gzip.open(path, "wt", newline="", encoding="utf-8", compresslevel=6) as handle:
                writer = csv.writer(handle, lineterminator="\n")
                writer.writerow(columns)
                sql = f'SELECT {_quote_columns(columns)} FROM "{table}"{where}'
                for row in src_conn.execute(sql, params):
                    writer.writerow([_cell(value) for value in row])
                    rows += 1
            tables[table] = {
                "rows": rows,
                "columns": columns,
                "types": types,
                "file": file_name,
                "date_column": DATE_COLUMNS.get(table),
            }
        info = {
            "format": SEED_FORMAT,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "cutoff": cutoff,
            "source": src_path.name,
            "tables": tables,
            "total_rows": sum(int(item["rows"]) for item in tables.values()),
        }
        with (out / "manifest.json").open("w", encoding="utf-8") as handle:
            json.dump(info, handle, ensure_ascii=False, indent=2)
        return info
    finally:
        src_conn.close()


def _manifest(seed_dir: Path) -> dict[str, Any] | None:
    path = seed_dir / "manifest.json"
    if not path.is_file():
        return None
    try:
        with path.open(encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(info, dict) or info.get("format") != SEED_FORMAT:
        return None
    return info


def _load_table(
    conn: sqlite3.Connection,
    seed_dir: Path,
    table: str,
    info: dict[str, Any],
    on_rows: RowReport | None,
) -> int:
    columns = [str(column) for column in info.get("columns", [])]
    name = str(info.get("file") or "")
    path = _safe_file(seed_dir, name)
    if not columns or not path.is_file():
        raise FileNotFoundError(f"{table} 种子文件缺失: {path}")
    types = {str(key): str(value) for key, value in (info.get("types") or {}).items()}
    total = int(info.get("rows") or 0)
    # 兼容旧种子快照：只装载目标表现存的列（例如分类表已移除 source/confirmed_at）。
    target_columns = {
        str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    }
    kept = [(index, column) for index, column in enumerate(columns) if column in target_columns]
    if not kept:
        raise ValueError(f"{table} 种子列与目标表没有交集")
    insert_columns = [column for _, column in kept]
    placeholders = ", ".join("?" for _ in insert_columns)
    sql = (
        f'INSERT OR REPLACE INTO "{table}" ({_quote_columns(insert_columns)}) '
        f"VALUES ({placeholders})"
    )
    done = 0
    with gzip.open(path, "rt", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        if header != columns:
            raise ValueError(f"{table} 种子列与 manifest 不一致")
        batch: list[list[Any]] = []
        for raw in reader:
            batch.append(
                [
                    _convert(raw[index], types.get(columns[index], ""))
                    for index, _ in kept
                ]
            )
            if len(batch) >= BATCH_ROWS:
                conn.executemany(sql, batch)
                conn.commit()
                done += len(batch)
                batch.clear()
                if on_rows:
                    on_rows(table, done, total)
        if batch:
            conn.executemany(sql, batch)
            conn.commit()
            done += len(batch)
    if on_rows:
        on_rows(table, done, total)
    return done


class SeedStore:
    """代码库自带种子快照的读取器；只在目标表为空时装载，重复执行安全。"""

    def __init__(self, seed_dir: str | Path | None = None) -> None:
        self.seed_dir = Path(seed_dir) if seed_dir else SEED_DIR

    def manifest(self) -> dict[str, Any] | None:
        return _manifest(self.seed_dir)

    def available(self) -> bool:
        return self.manifest() is not None

    def restore(
        self,
        conn: sqlite3.Connection,
        on_rows: RowReport | None = None,
    ) -> dict[str, Any]:
        """把种子装进空表；返回截止日、装载表和行数。

        全新库（etfs/etf_daily 均为空）中，建表时自动播种的 app_meta / 分类元数据表
        会用种子内容整体替换，避免默认下拉选项挡住种子里的分类维护结果；已有业务
        数据的库仍按表跳过，不覆盖现有编辑。任何待装载表缺文件都整体降级为在线重建。
        """
        info = self.manifest()
        if info is None:
            return {"skipped": "代码库未附带可用的种子快照"}
        fresh_db = not _has_rows(conn, "etfs") and not _has_rows(conn, "etf_daily")
        missing: list[str] = []
        for table in SEED_TABLES:
            meta = info.get("tables", {}).get(table)
            if not meta:
                continue
            if _has_rows(conn, table) and not (fresh_db and table in AUTO_SEEDED_TABLES):
                continue
            name = str(meta.get("file") or "")
            if not name or not _safe_file(self.seed_dir, name).is_file():
                missing.append(table)
        if missing:
            return {"skipped": f"种子文件缺失({len(missing)} 张表): {', '.join(missing[:5])}"}

        restored: dict[str, int] = {}
        existing: list[str] = []
        for table in SEED_TABLES:
            meta = info.get("tables", {}).get(table)
            if not meta:
                missing.append(table)
                continue
            if _has_rows(conn, table):
                if fresh_db and table in AUTO_SEEDED_TABLES:
                    with conn:
                        conn.execute(f'DELETE FROM "{table}"')
                else:
                    existing.append(table)
                    continue
            restored[table] = _load_table(conn, self.seed_dir, table, meta, on_rows)
        if not restored:
            return {
                "cutoff": info.get("cutoff"),
                "tables": {},
                "rows": 0,
                "existing": existing,
                "reused": True,
            }
        return {
            "cutoff": info.get("cutoff"),
            "tables": restored,
            "rows": sum(restored.values()),
            "existing": existing,
        }
