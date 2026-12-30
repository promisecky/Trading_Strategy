"""模块边界守卫：finance 只能通过顶层六个 `<pkg>_api.py` 被上层调用（防飞线回归）。

规则（与 CLAUDE.md / docs/data-pipeline.md §15 同口径）：
1. `app/api`、`app/application`、`app/scheduler` 源码只允许 import
   `app.finance.<pkg>_api`（marketdata/macro/rankings/allweather/calendar/today 六个门面文件），
   禁止任何 finance 内部模块路径（读写合并别名已删除，只有 Reader/Writer）；
2. finance 工厂函数（`get_*_reader()/get_*_writer()`）只允许在 `app/composition.py`
   调用，其他上层模块一律用注入的依赖；
3. `tests/` 白盒基线冻结：允许既有测试继续 import 被测模块内部（引擎纯函数
   等细粒度测试的必要豁免），但新增内部导入必须先进基线——新代码不允许再飞线。
"""

from __future__ import annotations

import ast
import pathlib
import re

BACKEND = pathlib.Path(__file__).resolve().parents[1]
UPPER_DIRS = ("api", "application", "scheduler")
# finance 对外唯一门面：`app/finance/<pkg>_api.py` 六个文件（子包内部不再有 api.py）
FINANCE_API_MODULES = frozenset(
    f"pentad.finance.{pkg}_api"
    for pkg in (
        "marketdata",
        "macro",
        "rankings",
        "allweather",
        "calendar",
        "today",
        "classification",
        "quality",
    )
)

FACTORY_NAMES = {
    "get_calendar_reader",
    "get_calendar_writer",
    "get_market_reader",
    "get_market_writer",
    "get_macro_reader",
    "get_macro_writer",
    "get_ranking_reader",
    "get_ranking_writer",
    "get_allweather_reader",
    "get_allweather_writer",
    "get_etf_catalog_reader",
    "get_etf_flows_reader",
    "get_etf_flows_writer",
    "get_today_reader",
    "get_today_writer",
}

# tests/ 白盒基线（file:module）。新增条目=引入新的内部依赖，需先评审；
# 目标是随重构逐步清空跨包条目，仅保留“被测模块自身内部”的白盒豁免。
TESTS_INTERNAL_BASELINE = frozenset(
    """
test_allweather_history_revision.py:pentad.finance.allweather.data.store
test_allweather_history_revision.py:pentad.finance.allweather.engine.models
test_allweather_history_revision.py:pentad.finance.allweather.engine.step
test_allweather_intraday_flap.py:pentad.finance.allweather.engine.models
test_allweather_intraday_flap.py:pentad.finance.allweather.engine.regime
test_allweather_intraday_flap.py:pentad.finance.allweather.engine.step
test_allweather_overlay.py:pentad.finance.allweather.data.store
test_allweather_overlay.py:pentad.finance.allweather.engine.models
test_allweather_overlay.py:pentad.finance.allweather.engine.factors.volatility
test_allweather_overlay.py:pentad.finance.allweather.engine.sizing
test_allweather_overlay.py:pentad.finance.allweather.engine.step
test_allweather_preview_parity.py:pentad.finance.allweather
test_allweather_preview_parity.py:pentad.finance.allweather.data.facts
test_allweather_preview_parity.py:pentad.finance.allweather.data.store
test_allweather_preview_parity.py:pentad.finance.allweather.engine.models
test_allweather_preview_parity.py:pentad.finance.allweather.runtime.pipeline
test_allweather_preview_parity.py:pentad.finance.allweather.runtime.preview
test_allweather_preview_parity.py:pentad.finance.allweather.runtime.preview.facts
test_allweather_preview_parity.py:pentad.finance.allweather.runtime.preview.models
test_allweather_preview_parity.py:pentad.finance.allweather.runtime.preview.payload
test_allweather_preview_parity.py:pentad.finance.rankings.constants
test_allweather_preview_parity.py:pentad.finance.rankings.split_consensus
test_allweather_preview_parity.py:pentad.finance.rankings.split_risk
test_allweather_regime.py:pentad.finance.allweather.data.facts
test_allweather_regime.py:pentad.finance.allweather.engine.models
test_allweather_regime.py:pentad.finance.allweather.engine.regime
test_allweather_regime.py:pentad.finance.allweather.runtime.preview
test_allweather_regime.py:pentad.finance.allweather.runtime.preview.facts
test_allweather_schedule.py:pentad.finance.allweather.engine.calendar
test_allweather_schedule.py:pentad.finance.allweather.engine.models
test_allweather_schedule.py:pentad.finance.allweather.engine.step
test_allweather_split_clean.py:pentad.finance.allweather.engine.models
test_allweather_split_clean.py:pentad.finance.allweather.engine.step
test_allweather_split_consensus.py:pentad.finance.allweather
test_allweather_split_consensus.py:pentad.finance.allweather.data.store
test_allweather_split_consensus.py:pentad.finance.allweather.engine.models
test_allweather_split_consensus.py:pentad.finance.allweather.engine.step
test_allweather_split_consensus.py:pentad.finance.allweather.engine.targets.builder
test_allweather_split_consensus.py:pentad.finance.rankings.split_consensus
test_allweather_split_consensus.py:pentad.finance.rankings.split_consensus_data
test_allweather_theme_overlay.py:pentad.finance.allweather.data
test_allweather_theme_overlay.py:pentad.finance.allweather.data.store
test_allweather_theme_overlay.py:pentad.finance.allweather.engine.models
test_allweather_theme_overlay.py:pentad.finance.allweather.engine.step
test_allweather_theme_overlay.py:pentad.finance.allweather.engine.factors.theme
test_classification_management.py:pentad.finance.classification.repositories
test_daily_close_fast_path.py:pentad.finance.marketdata
test_daily_close_fast_path.py:pentad.finance.marketdata.service
test_decision_matrix.py:pentad.finance.allweather.engine.models
test_decision_matrix.py:pentad.finance.allweather.engine.regime
test_decision_matrix.py:pentad.finance.allweather.engine.step
test_decision_matrix.py:pentad.finance.rankings.constants
test_etf_categories.py:pentad.finance.classification.repositories
test_etf_coverage.py:pentad.finance.marketdata.repositories
test_etf_data_quality.py:pentad.finance.allweather.data
test_etf_data_quality.py:pentad.finance.quality
test_etf_data_quality.py:pentad.finance.marketdata.repositories
test_etf_flows.py:pentad.finance.marketdata
test_ex_dividend_daily_return.py:pentad.finance.allweather.data.facts
test_ex_dividend_daily_return.py:pentad.finance.allweather.engine.execution.valuation
test_ex_dividend_daily_return.py:pentad.finance.allweather.engine.models
test_ex_dividend_daily_return.py:pentad.finance.allweather.numpy_tasks.facts
test_ex_dividend_daily_return.py:pentad.finance.rankings
test_ex_dividend_daily_return.py:pentad.finance.today.view
test_intraday_snapshot.py:pentad.finance.allweather.runtime.preview
test_macro_factors.py:pentad.finance.allweather.data.facts
test_macro_factors.py:pentad.finance.allweather.engine.factors.volatility
test_macro_factors.py:pentad.finance.allweather.engine.sizing
test_macro_factors.py:pentad.finance.macro.data
test_macro_factors.py:pentad.finance.macro
test_macro_factors.py:pentad.finance.macro.history
test_macro_factors.py:pentad.finance.macro.indicator
test_macro_factors.py:pentad.finance.today.sampling
test_macro_factors.py:pentad.finance.today.view
test_macro_split_facts.py:pentad.finance.macro.data
test_macro_split_facts.py:pentad.finance.macro
test_numpy_tasks.py:pentad.finance.allweather.data.facts
test_numpy_tasks.py:pentad.finance.allweather.numpy_tasks.facts
test_numpy_tasks.py:pentad.finance.macro
test_numpy_tasks.py:pentad.finance.rankings
test_numpy_tasks.py:pentad.finance.rankings.numpy_tasks
test_numpy_tasks.py:pentad.finance.rankings.numpy_tasks.attack
test_peer_strategies.py:pentad.finance.allweather.data.store
test_peer_strategies.py:pentad.finance.allweather.engine.models
test_peer_strategies.py:pentad.finance.allweather.runtime.peers
test_share_scale_rebuild.py:pentad.finance.allweather.data.theme_flow
test_share_scale_rebuild.py:pentad.finance.rankings.numpy_tasks.inputs
test_share_scale_rebuild.py:pentad.finance.rankings.scoring
test_smoke.py:pentad.finance.rankings.targets
test_split_risk.py:pentad.finance.classification.categories
test_split_risk.py:pentad.finance.rankings
test_split_risk.py:pentad.finance.rankings.constants
test_split_risk.py:pentad.finance.rankings.numpy_tasks
test_split_risk.py:pentad.finance.rankings.split_risk
test_split_risk.py:pentad.finance.rankings.split_risk_data
test_today_rebalance.py:pentad.finance.allweather.runtime
test_today_settled.py:pentad.finance.allweather.runtime.preview
test_today_settled.py:pentad.finance.rankings
test_universe.py:pentad.finance.classification.universe
""".strip().splitlines()
)


def _iter_py(prefixes: tuple[str, ...]):
    for prefix in prefixes:
        yield from sorted((BACKEND / prefix).rglob("*.py"))


def _imported_modules(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            mods.append(node.module)
        elif isinstance(node, ast.Import):
            mods.extend(alias.name for alias in node.names)
    return mods


def _is_allowed_finance_module(module: str) -> bool:
    return module in FINANCE_API_MODULES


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

def test_upper_layers_only_import_finance_api() -> None:
    """app/api、app/application、app/scheduler 禁止 import finance 内部模块。"""
    offenders: list[str] = []
    for path in _iter_py(UPPER_DIRS):
        for module in _imported_modules(path):
            if module.startswith("pentad.finance.") or module == "pentad.finance":
                if not _is_allowed_finance_module(module):
                    rel = path.relative_to(BACKEND)
                    offenders.append(f"{rel}: {module}")
    assert not offenders, "上层出现 finance 内部 import（只允许 *.api）：\n" + "\n".join(offenders)


def test_finance_factories_only_called_in_composition() -> None:
    """finance 工厂只允许 composition.py 调用；上层文件一律注入依赖。"""
    offenders: list[str] = []
    for path in _iter_py(UPPER_DIRS):
        if path.name == "composition.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in FACTORY_NAMES:
                    rel = path.relative_to(BACKEND)
                    offenders.append(f"{rel}:{node.lineno}: {node.func.id}()")
    assert not offenders, "上层出现直接工厂调用（应经 composition 注入 Readers/Writer）：\n" + "\n".join(offenders)


def test_tests_internal_imports_within_frozen_baseline() -> None:
    """tests/ 白盒基线棘轮：新增内部 import 必须先入基线并评审，禁止继续扩散。"""
    found: set[str] = set()
    for path in sorted((BACKEND / "tests").glob("*.py")):
        if path.name == "test_module_boundaries.py":
            continue
        for module in _imported_modules(path):
            if not module.startswith("pentad.finance."):
                continue
            if _is_allowed_finance_module(module):
                continue
            if module == "pentad.finance" or module == "pentad.finance.schema":
                continue
            found.add(f"{path.name}:{module}")
    new = found - set(TESTS_INTERNAL_BASELINE)
    missing = set(TESTS_INTERNAL_BASELINE) - found
    assert not new, "tests 新增了内部 import（请改走 api，或评审后加入基线）：\n" + "\n".join(sorted(new))
    assert not missing, (
        "tests 基线存在已清理条目（好样的！请从 TESTS_INTERNAL_BASELINE 删除）：\n"
        + "\n".join(sorted(missing))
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
        rel = str(path.relative_to(BACKEND))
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
