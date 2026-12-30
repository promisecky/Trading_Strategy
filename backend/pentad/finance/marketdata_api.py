"""L1 原始行情模块对外接口（marketdata 子包边界）。

分层位置：本文件是 marketdata 的唯一对外边界；上层（application / api / scheduler）
只依赖这里的 Protocol 与工厂函数，不得 import `marketdata.*` 内部实现。
具体实现由 `marketdata/service.py::MarketDataService` 提供，内部再分派到
`jobs.py`（抓取/落库）、`repositories/*`（读写表）与 `sources/*`（外部行情源）。

读写拆分（Backend code style SOP §5 写入路径唯一的类型化表达）：
- `MarketDataReader`：只读查询与不落库的实时计算（如实时行情 `quotes`，联网抓取但
  不写任何表，语义等同只读）；
- `MarketDataWriter`：写库/联网刷新/回填/分类元数据落库与修复标记，是 L1 表的唯一
  写入口集合；
- 不提供读写合并别名：上层必须按用途声明 Reader 或 Writer，边界即文档。

页面级明细读取（清单覆盖分页、日线/份额明细）属于 `MarketDataReader`；
ETF 分类与暴露读写见 `classification_api`，变化审计与自检见 `quality_api`。
`EtfFlowsReader` / `EtfFlowsWriter`：`etf_flow_daily` 份额流量页读模型与唯一写入口。

纯函数 re-export（上层与测试不得再 import `marketdata.kline` 内部）：
`KLINE_PERIODS` / `resample_bars` / `attach_macd` / `latest_macd_state`。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.classification.universe import (  # noqa: F401 — 共享股票池谓词的对外 re-export
    EQUITY_FUND_TYPE,
    NON_EQUITY_CATEGORIES,
    is_equity_etf,
    load_etf_meta,
)
from pentad.finance.marketdata.kline import aggregate as _kline_aggregate
from pentad.finance.marketdata.kline import macd as _kline_macd
from pentad.finance.marketdata.kline import states as _kline_states

KLINE_PERIODS: tuple[str, ...] = tuple(_kline_aggregate.PERIODS)


def resample_bars(rows: Sequence[dict[str, Any]], period: str) -> list[dict[str, Any]]:
    """K 线重采样（day/week/month 见 `KLINE_PERIODS`）；纯计算，不读库。"""
    return _kline_aggregate.resample(list(rows), period)


def attach_macd(bars: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """给 K 线序列附 MACD DIF/DEA/柱；纯计算，全历史预热口径。"""
    return _kline_macd.attach(list(bars))


def latest_macd_state(bars: Sequence[dict[str, Any]], period: str) -> dict[str, Any] | None:
    """取序列末端的 MACD 收敛/扩散与水上水下状态；空序列返回 None；纯计算。"""
    return _kline_states.latest(list(bars), period)


class MarketDataReader(Protocol):
    """L1 只读查询接口：不写任何表；`quotes` 允许联网但不落库。"""

    def active_codes(self) -> list[str]:
        """当前在册（status=active）ETF 代码列表；只读 `etfs` 表。"""
        ...

    def all_codes(self) -> list[str]:
        """全部已收录 ETF 代码（含退市）；只读 `etfs` 表。"""
        ...

    def missing_codes(self, day: str) -> list[str]:
        """`day` 尚无日线记录的在册代码；只读 `etf_daily`/`etfs`，供写入方选批。"""
        ...

    def final_bar_ready(self, now: Any = None) -> bool:
        """目标日 16:15 终值行情是否就绪（纯时间判断，不查库不联网）。"""
        ...

    def daily_latest(self) -> str | None:
        """`etf_daily` 已入库的最新日期；空表返回 None；只读。"""
        ...

    def quotes(
        self, codes: Sequence[str], timeout: float | None = None
    ) -> dict[str, dict[str, Any]]:
        """批量实时行情（联网但不落库）：code -> 行情字段；抓取失败返回空 dict。"""
        ...

    def is_trading_time(self, now: Any = None) -> bool:
        """当前（或给定时刻）是否处于 A 股连续竞价时段；纯时间判断。"""
        ...

    def qfq_revision(self) -> str:
        """前复权数据版本标记（复权事件表聚合哈希）；无记录返回空串；只读。"""
        ...

    def share_scale_revision(self) -> str:
        """份额折算甄别版本标记；只读 `etf_share_scale`/水位。"""
        ...

    def list_with_coverage(self) -> list[dict[str, Any]]:
        """全量 ETF 清单 + 每只 K线/份额覆盖状态；只读 `etfs/etf_daily/etf_shares`。"""
        ...

    def list_coverage_page(
        self,
        status: str = "all",
        q: str | None = None,
        page: int = 1,
        page_size: int = 50,
        sort_by: str = "code",
        sort_order: str = "asc",
    ) -> dict[str, Any]:
        """ETF 原始数据分页读模型（搜索/筛选/排序/分页 + 全局统计）；非法值抛 ValueError。"""
        ...

    def daily_history(self, code: str, limit: int = 800) -> list[dict[str, Any]]:
        """某 ETF 最近 `limit` 条日线（qfq close + raw_close）；只读 `etf_daily`。"""
        ...

    def shares_history(self, code: str, limit: int = 2000) -> list[dict[str, Any]]:
        """某 ETF 最近 `limit` 条份额；只读 `etf_shares`。"""
        ...

    def share_scale_events(self, code: str) -> list[dict[str, Any]]:
        """某 ETF 份额折算/拆分甄别事件（date/method/ratio）；只读 `etf_share_scale`。"""
        ...


class MarketDataWriter(Protocol):
    """L1 写入接口：写原始表（清单/日线/份额/指数/复权/折算），全部伴随联网抓取或本地重算。"""

    def refresh_universe(self) -> dict[str, Any]:
        """刷新在册 ETF 清单并标记长期缺席标的退市；写 `etfs`，返回新增/更新统计。"""
        ...

    def ensure_daily(self, day: str, codes: Sequence[str] | None = None) -> dict[str, Any]:
        """确保 `day` 的 ETF 日线终值落库。

        盘后终值就绪或次日盘前/非交易日补上一交易日时走批量行情快路径，仅对除权
        标的补拉 qfq 重叠 K 线；其余回退逐只 K 线。只写 `etf_daily`（及复权事件/
        变化日志），不触碰派生表。被限流时返回含 `blocked` 的结果，不抛异常。
        """
        ...

    def backfill_daily_full(self) -> dict[str, Any]:
        """全历史回填 ETF 日线（联网 + 写 `etf_daily`）；返回逐代码统计。"""
        ...

    def backfill_daily_incremental(self, cutoff: str) -> dict[str, Any]:
        """种子恢复后的增量回填：只补 `cutoff` 之后与从未有 K 线的标的；无缺口时跳过。"""
        ...

    def ensure_index(self, day: str) -> dict[str, Any]:
        """确保指数日线最新；写 `index_daily`（联网拉 CSIndex）。"""
        ...

    def backfill_index(self) -> dict[str, Any]:
        """指数全历史回填；写 `index_daily`。"""
        ...

    def ensure_shares(self, day: str, recent_days: int = 4) -> dict[str, Any]:
        """补全截至 `day` 的 ETF 份额（联网 akshare，写 `etf_shares`）。"""
        ...

    def backfill_shares_range(self, end: str, recent_days: int = 0) -> dict[str, Any]:
        """区间份额回填（写 `etf_shares`）；`recent_days=0` 表示从最早缺失日补齐。"""
        ...

    def detect_share_conversions(self, since: str | None = None) -> dict[str, Any]:
        """甄别份额折算/拆分事件；写 `etf_share_scale` 与变化日志，返回事件统计。"""
        ...

    def audit_adjustments(self) -> dict[str, Any]:
        """复权审计：比对现价 prev_close 与库存前收，补记除权/拆分事件；写复权事件表。"""
        ...

    def mark_data_changes_repaired(self, ids: list[int], repaired_until: str) -> int:
        """把已重算完成的待修复历史变化标记为 repaired；返回标记条数。"""
        ...

    def sync_derived_revisions(self, repaired_until: str) -> dict[str, Any]:
        """记录派生数据已同步到当前 qfq/份额/分类版本；写派生版本标记。"""
        ...


# 进程内单例：Reader/Writer 共用同一个 MarketDataService 实例，
# 保证 L1 写入路径唯一（SOP §5）。首次调用才导入实现，避免模块初始化耦合。
if TYPE_CHECKING:
    from pentad.finance.marketdata.service import MarketDataService

_SERVICE: MarketDataService | None = None


def _service() -> MarketDataService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.marketdata.service import MarketDataService

        _SERVICE = MarketDataService()
    return _SERVICE


def get_market_reader() -> MarketDataReader:
    """返回 L1 只读接口（进程内单例）；读模型/查询用例使用。"""
    return _service()


def get_market_writer() -> MarketDataWriter:
    """返回 L1 写入接口（与 Reader 同一单例）；仅写入用例（经 TaskRunner）使用。"""
    return _service()


class EtfFlowsReader(Protocol):
    """`etf_flow_daily` 份额流量只读接口（/flows 页与指数合并成本/筹码）。

    实现落点 `flows.py::EtfFlowsService`；宽基单口径（计算时已过滤 category）。
    """

    def meta(self, conn: sqlite3.Connection) -> dict[str, Any]:
        """流量表覆盖元信息（首/末日期、行数）；只读。"""
        ...

    def daily_series(self, conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
        """区间每日全市场净申赎序列；只读。"""
        ...

    def day_detail(self, conn: sqlite3.Connection, day: str, limit: int = 8) -> dict[str, Any]:
        """单日 Top 增/减宽基明细；只读。"""
        ...

    def range_stats(
        self, conn: sqlite3.Connection, start: str, end: str, top_n: int = 20
    ) -> dict[str, Any]:
        """区间累计、单基金 TOP 增/减、金额最大单日；只读。"""
        ...

    def cost_and_chips(
        self, conn: sqlite3.Connection, code: str, start: str, end: str
    ) -> dict[str, Any]:
        """单只宽基移动加权成本线 + 筹码分布；只读。"""
        ...

    def index_buckets(self, conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
        """区间内跟踪指数分桶（哪些指数有流量数据）；只读。"""
        ...

    def cost_and_chips_by_index(
        self, conn: sqlite3.Connection, label: str, start: str, end: str
    ) -> dict[str, Any]:
        """指数合并移动加权成本线 + 筹码分布（以指数点位表达）；只读。"""
        ...

    def flow_overview(self, conn: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
        """区间流量总览（国家队动向汇总口径）；只读。"""
        ...


class EtfFlowsWriter(Protocol):
    """`etf_flow_daily` 唯一写接口；只应经 `RefreshEtfFlows` 用例由 TaskRunner 串行触发。"""

    def refresh(
        self,
        conn: sqlite3.Connection,
        full: bool = False,
        end: str | None = None,
        report: Any = None,
    ) -> dict[str, Any]:
        """重算宽基日度净申赎物化表：full=先清表全量重建，否则从已存最大日增量。

        返回 `{"mode", "from", "rows"}` 回执；sqlite3.Error 直接抛出由 TaskRunner 记录。
        """
        ...


_FLOWS: EtfFlowsReader | None = None


def get_etf_flows_reader() -> EtfFlowsReader:
    """返回份额流量只读接口（进程内单例）；/flows 页读模型使用。"""
    global _FLOWS
    if _FLOWS is None:
        from pentad.finance.marketdata.flows import EtfFlowsService

        _FLOWS = EtfFlowsService()
    return _FLOWS


def get_etf_flows_writer() -> EtfFlowsWriter:
    """返回份额流量写接口（与 Reader 同一单例）；仅 `RefreshEtfFlows` 用例使用。"""
    return get_etf_flows_reader()  # type: ignore[return-value]
