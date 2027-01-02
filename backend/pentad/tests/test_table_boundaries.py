"""SQL 基线与建表一致性。"""

import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]

# ---- SQL 裸表名棘轮基线（存量登记，只减不增；迁移到 schema 常量后请下调对应条目） ----
RAW_SQL_TABLE_COUNTS = {
    "api/routers/dictionary/allweather.py": 14,
    "api/routers/dictionary/calendar.py": 1,
    "api/routers/dictionary/macro.py": 7,
    "api/routers/dictionary/rankings.py": 26,
    "application/commands/repair.py": 2,
    "application/commands/shares.py": 1,
    "application/queries/rebalance_events.py": 2,
    "application/queries/records.py": 5,
    "application/queries/today/segment.py": 9,
    "application/runtime/watermarks.py": 7,
    "application/seed/runner.py": 1,
    "finance/allweather/data/facts.py": 13,
    "finance/allweather/data/store.py": 5,
    "finance/allweather/data/theme_flow.py": 9,
    "finance/allweather/numpy_tasks/facts.py": 6,
    "finance/allweather/runtime/official.py": 2,
    "finance/allweather/runtime/preview/facts.py": 2,
    "finance/allweather/runtime/preview/payload.py": 2,
    "finance/classification/repositories/categories.py": 27,
    "finance/classification/repositories/classification_admin.py": 11,
    "finance/classification/repositories/exposures.py": 6,
    "finance/classification/repositories/metadata.py": 21,
    "finance/classification/service.py": 7,
    "finance/classification/universe.py": 3,
    "finance/macro/build.py": 8,
    "finance/macro/history.py": 3,
    "finance/macro/indicator.py": 2,
    "finance/macro/numpy_task.py": 7,
    "finance/macro/snapshot.py": 3,
    "finance/macro/split_facts.py": 5,
    "finance/marketdata/flows.py": 9,
    "finance/marketdata/jobs.py": 6,
    "finance/marketdata/kline/states.py": 1,
    "finance/marketdata/repositories/adjustments.py": 12,
    "finance/marketdata/repositories/daily.py": 12,
    "finance/marketdata/repositories/etfs.py": 41,
    "finance/marketdata/repositories/indices.py": 6,
    "finance/marketdata/repositories/shares.py": 13,
    "finance/marketdata/service.py": 2,
    "finance/quality/inspection.py": 20,
    "finance/quality/service.py": 1,
    "finance/rankings/build.py": 9,
    "finance/rankings/defense.py": 5,
    "finance/rankings/factors.py": 1,
    "finance/rankings/numpy_tasks/inputs.py": 9,
    "finance/rankings/numpy_tasks/runner.py": 4,
    "finance/rankings/scoring/features.py": 5,
    "finance/rankings/split_consensus_data.py": 6,
    "finance/rankings/split_risk_data.py": 10,
    "finance/today/sampling/intraday.py": 6,
    "finance/today/view/settled.py": 14,
    # 本仓自定义跟投模块(原样保留的存量 SQL; 新代码禁止继续增加裸表名)
    "follow/market.py": 10,
    "follow/service.py": 1,
}  # 基准合计 409 + 本仓 follow 11


_RAW_SQL_TABLE_PAT = re.compile(
    r"(?i)\b(?:FROM|JOIN|INTO|UPDATE)\s+"
    r"((?:etf|fact|ranking|allweather|strategy)[a-z_]*|indices|index_daily|etfs|trade_calendar|today_snapshot|today_day|app_meta)\b"
)

def test_sql_raw_table_names_ratchet() -> None:
    """SQL 裸表名棘轮：存量文件不得超过登记计数，新文件不得出现裸表名。

    表名唯一出处是各域 `schema.py` 的 `T_*` 常量；拼接 SQL 应引用常量。
    存量基线计数见 RAW_SQL_TABLE_COUNTS（只减不增），每迁移一处就把基线调小，禁止任何方向的增长。
    """
    counts: dict[str, int] = {}
    for path in sorted(BACKEND.rglob("*.py")):
        if path.parts[len(BACKEND.parts)] in {"tests", "scripts", "seed", "__pycache__"}:
            continue
        rel = path.relative_to(BACKEND).as_posix()
        if path.name in {"schema.py", "pipeline_schema.py"} or rel == "finance/allweather/data/store.py":
            continue
        n = len(_RAW_SQL_TABLE_PAT.findall(path.read_text(encoding="utf-8")))
        if n:
            counts[rel] = n
    grown = {
        f: f"{counts[f]}>{RAW_SQL_TABLE_COUNTS.get(f, 0)}"
        for f in counts
        if counts[f] > RAW_SQL_TABLE_COUNTS.get(f, 0)
    }
    assert not grown, "出现新增/回涨的 SQL 裸表名（必须引用 schema 的 T_* 常量）：\n" + "\n".join(
        f"  {f}: {v}" for f, v in sorted(grown.items())
    )


def test_table_dictionary_matches_created_tables() -> None:
    """表名字典 = 唯一事实源：空库 ensure_schemas 建出的表集合必须与
    `data/*_schema.py` + core 两个 schema 的 `T_*` 字典完全一致。

    字典外的表、字典里没建的表，任何一侧都算漂移，直接失败。
    """
    import sqlite3

    from pentad.composition import ensure_schemas

    # 声明侧：抓取所有 schema 模块的 T_* 常量值
    declared: set[str] = set()
    schema_files = sorted((BACKEND / "finance" / "data").glob("*_schema.py"))
    schema_files += [BACKEND / "core" / "schema.py", BACKEND / "core" / "pipeline_schema.py"]
    for f in schema_files:
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r'^T_[A-Z0-9_]+ = "([a-z0-9_]+)"', src, re.M):
            declared.add(m.group(1))
    # allweather 域字典定义在 allweather_schema（data/ 下已覆盖）；store 的 T_* 同源不重复登记

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    actual = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    } - {"sqlite_sequence"}

    missing_in_dict = sorted(actual - declared)
    missing_in_db = sorted(declared - actual)
    assert not missing_in_dict, f"库里建出了字典外的表: {missing_in_dict}"
    assert not missing_in_db, f"字典声明但未建的表: {missing_in_db}"
