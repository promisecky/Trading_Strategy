"""L1 原始行情服务：清单、K线、份额、指数、复权、实时行情。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.calendar_api import get_calendar_reader
from pentad.finance.marketdata import jobs
from pentad.finance.marketdata.repositories import adjustments as adjust_repo
from pentad.finance.marketdata.repositories import daily as daily_repo
from pentad.finance.marketdata.repositories import etfs as etf_repo
from pentad.finance.marketdata.sources import realtime


def _can_use_quote_close(day: str, now: datetime, calendar: Any) -> bool:
    """判断目标日期是否仍可由实时批量行情代表其最终收盘。

    - 当天：仅在 16:15 终值就绪后可用；
    - 上一交易日：在次日盘前（09:15 前）或非交易日，行情源仍返回上一交易日的最终
      OHLCV，可用批量快路径；进入当日交易时段后行情切换到当天，不再代表上一日。
    """
    today = now.date().isoformat()
    if day > today:
        return False
    if day == today:
        return jobs.final_bar_ready(now)
    previous = calendar.last_trading_day((now.date() - timedelta(days=1)).isoformat())
    if day != previous:
        return False
    if not calendar.is_trading_day(today):
        return True
    return (now.hour, now.minute) < (9, 15)


class MarketDataService:
    """只读写 facts 拥有的 L1 表；不依赖其他业务模块。"""

    def active_codes(self) -> list[str]:
        return etf_repo.active_codes()

    def all_codes(self) -> list[str]:
        return etf_repo.all_codes()

    def refresh_universe(self) -> dict[str, Any]:
        return jobs.refresh_etf_list()

    def missing_codes(self, day: str) -> list[str]:
        return etf_repo.active_missing_bar(day)

    def ensure_daily(
        self, day: str, codes: Sequence[str] | None = None
    ) -> dict[str, Any]:
        """确保某交易日的 ETF 日线终值落库。

        当日盘后（16:15 终值就绪后）以及次日盘前/非交易日补上一交易日时，行情源仍
        返回目标日的最终 OHLCV，走批量行情快路径：一次批量报价写目标日 OHLCV，仅当
        ``prev_close`` 与本地前收不一致（除权/拆分）时为异常标的补拉 qfq 重叠 K 线；
        其余历史日期或已进入新交易日盘中后回退逐只 K 线路径。只写 ``etf_daily``
        （及复权事件/变化日志），不触碰派生表；上游批量行情不可用或行情日期与目标日
        不匹配时自动回退旧 K 线路径，结果字段与 ``backfill_daily`` 兼容。
        """
        selected = list(codes) if codes is not None else self.missing_codes(day)
        if not selected:
            return {"etfs": 0, "rows": 0, "blocked": False}
        if _can_use_quote_close(day, datetime.now(), get_calendar_reader()):
            return jobs.backfill_daily_close(day, codes=selected)
        return jobs.backfill_daily(codes=selected)

    def backfill_daily_full(self) -> dict[str, Any]:
        return jobs.backfill_daily(full=True)

    def backfill_daily_incremental(self, cutoff: str) -> dict[str, Any]:
        """种子恢复后的增量：不重拉已有历史，跳过从未有过 K 线的旧标的。

        种子已覆盖最近交易日时直接跳过，避免部署当天仍对全市场发请求。
        """
        latest_trading = get_calendar_reader().last_trading_day(
            datetime.now().date().isoformat()
        )
        if not latest_trading or latest_trading <= cutoff:
            return {"etfs": 0, "rows": 0, "blocked": False, "message": "种子已覆盖最新交易日"}
        stats = daily_repo.stats_per_code()
        selected: list[str] = []
        for row in get_conn().execute(
            "SELECT code, list_date FROM etfs WHERE status='active' ORDER BY code"
        ):
            code = str(row["code"])
            list_date = str(row["list_date"])[:10] if row["list_date"] else None
            if code in stats or (list_date is not None and list_date > cutoff):
                selected.append(code)
        return jobs.backfill_daily(codes=selected)

    def ensure_index(self, day: str) -> dict[str, Any]:
        return jobs.backfill_index()

    def backfill_index(self) -> dict[str, Any]:
        return jobs.backfill_index()

    def backfill_shares_range(self, end: str, recent_days: int = 0) -> dict[str, Any]:
        return jobs.backfill_shares(recent_days=recent_days, end_date=end)

    def detect_share_conversions(self, since: str | None = None) -> dict[str, Any]:
        return jobs.detect_share_conversions(since=since)

    def final_bar_ready(self, now: Any = None) -> bool:
        return jobs.final_bar_ready(now)

    def daily_latest(self) -> str | None:
        row = get_conn().execute("SELECT MAX(date) FROM etf_daily").fetchone()
        return str(row[0])[:10] if row and row[0] else None

    def ensure_shares(self, day: str, recent_days: int = 4) -> dict[str, Any]:
        return jobs.backfill_shares(recent_days=recent_days, end_date=day)

    def audit_adjustments(self) -> dict[str, Any]:
        return jobs.audit_adjustments()

    def quotes(
        self, codes: Sequence[str], timeout: float | None = None
    ) -> dict[str, dict[str, Any]]:
        if timeout is None:
            return realtime.fetch_quotes(list(codes))
        return realtime.fetch_quotes(list(codes), timeout=timeout)

    def is_trading_time(self, now: Any = None) -> bool:
        return realtime.is_trading_time() if now is None else realtime.is_trading_time(now)

    def qfq_revision(self) -> str:
        return adjust_repo.qfq_revision(get_conn()) or ""

    def share_scale_revision(self) -> str:
        from pentad.finance.marketdata.repositories import shares as shares_repo

        return shares_repo.share_scale_revision(get_conn())

    # ---- 页面级明细读取（原 EtfCatalogReader 原始数据部分） ----

    def list_with_coverage(self) -> list[dict]:
        """全量 ETF 清单 + 每只 K线/份额覆盖状态；只读。"""
        return etf_repo.list_with_coverage()

    def list_coverage_page(
        self,
        status: str = "all",
        q: str | None = None,
        page: int = 1,
        page_size: int = 50,
        sort_by: str = "code",
        sort_order: str = "asc",
    ) -> dict:
        """ETF 原始数据分页读模型（搜索/筛选/排序/分页 + 全局统计）；只读。"""
        return etf_repo.list_coverage_page(
            status=status, q=q, page=page, page_size=page_size,
            sort_by=sort_by, sort_order=sort_order,
        )

    def daily_history(self, code: str, limit: int = 800) -> list[dict]:
        """某 ETF 最近 `limit` 条日线（qfq close + raw_close）；只读 `etf_daily`。"""
        return daily_repo.history(code, limit)

    def shares_history(self, code: str, limit: int = 2000) -> list[dict]:
        """某 ETF 最近 `limit` 条份额；只读 `etf_shares`。"""
        from pentad.finance.marketdata.repositories import shares as shares_repo

        return shares_repo.history(code, limit)

    def share_scale_events(self, code: str) -> list[dict]:
        """某 ETF 份额折算/拆分甄别事件（date/method/ratio）；只读 `etf_share_scale`。"""
        from pentad.finance.marketdata.repositories import shares as shares_repo

        return shares_repo.scale_events(code)
