"""L1 原始行情服务：清单、K线、份额、指数、复权、实时行情。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.calendar.api import get_api as get_calendar_api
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
        if _can_use_quote_close(day, datetime.now(), get_calendar_api()):
            return jobs.backfill_daily_close(day, codes=selected)
        return jobs.backfill_daily(codes=selected)

    def backfill_daily_full(self) -> dict[str, Any]:
        return jobs.backfill_daily(full=True)

    def backfill_daily_incremental(self, cutoff: str) -> dict[str, Any]:
        """种子恢复后的增量：不重拉已有历史，跳过从未有过 K 线的旧标的。

        种子已覆盖最近交易日时直接跳过，避免部署当天仍对全市场发请求。
        """
        latest_trading = get_calendar_api().last_trading_day(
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

    def sync_static_etf_categories(self) -> dict[str, Any]:
        """为缺少分类/暴露的 ETF 补充代码库默认种子，不覆盖已有编辑。

        已有数据库记录的网页/Agent 修改保持不变；只有实际补入缺失分类或暴露时
        才递增分类版本并写 etf_data_change，返回补充数量统计。
        """
        from pentad.finance.marketdata.repositories import categories as category_repo

        return category_repo.sync_static_categories(get_conn())

    def save_category_association(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新增/修改单只 ETF 的分类、主行业、板块与多行业暴露关联。

        校验分类/行业/板块元数据允许项及暴露权重约束；有变化时在一个事务内写
        etf_category/etf_industry_exposure、递增分类版本并记录待修复日志；
        返回规范化结果与 changed，输入非法抛 ValueError。
        """
        from pentad.finance.marketdata.repositories import classification_admin as admin

        return admin.save_category_association(payload)

    def delete_category_association(self, code: str) -> dict[str, Any]:
        """移除 ETF 分类与行业暴露关联并使其回到未分类。

        关联不存在抛 ValueError；成功时写库、递增分类版本并记录待修复日志，
        返回 `{"deleted": code}`。
        """
        from pentad.finance.marketdata.repositories import classification_admin as admin

        return admin.delete_category_association(code)

    def save_industry_exposures(self, code: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        """整体替换行业主题 ETF 的多行业暴露权重（合计 100%，主行业最大）。

        非行业主题、权重越界/重复/合计不为 100% 或主行业非最大时抛 ValueError；
        有变化时在事务内替换暴露、递增分类版本并记录待修复日志，返回规范化结果与 changed。
        """
        from pentad.finance.marketdata.repositories import classification_admin as admin

        return admin.save_industry_exposures(code, items)

    def create_category_option(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """新增分类/行业/板块下拉元数据选项（只写元数据表，不触碰派生版本）。

        kind 仅支持 category/industry/board；value 需为小写标识符且不可重复，
        label 必填。失败抛 ValueError，返回新建选项。
        """
        from pentad.finance.marketdata.repositories import metadata as metadata_repo

        return metadata_repo.create_option(kind, payload)

    def update_category_option(
        self, kind: str, value: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """修改下拉选项的标签、描述、排序或分类的行业/板块开关。

        value 不可改名，只更新传入字段且不触碰派生版本；选项不存在或字段非法抛
        ValueError，返回更新后的选项。
        """
        from pentad.finance.marketdata.repositories import metadata as metadata_repo

        return metadata_repo.update_option(kind, value, payload)

    def delete_category_option(self, kind: str, value: str) -> dict[str, Any]:
        """删除未被引用的下拉选项；仍被关联/暴露/板块联动使用时拒绝。

        只写元数据表，不触碰派生版本；成功返回 `{"deleted": value}`，
        仍被引用或不存在时抛 ValueError。
        """
        from pentad.finance.marketdata.repositories import metadata as metadata_repo

        return metadata_repo.delete_option(kind, value)

    def set_board_industries(self, board: str, industries: list[str]) -> dict[str, Any]:
        """整体替换板块关联行业；变化时触发分类版本递增与派生修复日志。

        industries 去重并校验合法；无变化返回 changed=False 不写库；
        有变化时在同一事务内替换、递增分类版本并写 etf_data_change，需要重建后生效。
        """
        from pentad.finance.marketdata.repositories import metadata as metadata_repo

        return metadata_repo.set_board_industries(board, industries)

    def data_self_check(self, limit: int = 10, include_theme_growth: bool = True) -> dict[str, Any]:
        """只读运行 ETF 原始数据与派生口径自检，返回结构化报告。"""
        from pentad.finance.marketdata import quality

        return quality.run_self_check(
            get_conn(), limit=limit, include_theme_growth=include_theme_growth
        ).to_dict()

    def pending_data_changes(self) -> list[dict[str, Any]]:
        """返回尚未被派生修复消费的 ETF 历史变化记录。"""
        from pentad.finance.marketdata import changes

        return [item.to_dict() for item in changes.pending_changes(get_conn())]

    def mark_data_changes_repaired(self, ids: list[int], repaired_until: str) -> int:
        """把已重算完成的待修复历史变化标记为 repaired。"""
        from pentad.finance.marketdata import changes

        return changes.mark_repaired(get_conn(), ids, repaired_until)

    def sync_derived_revisions(self, repaired_until: str) -> dict[str, Any]:
        """记录派生数据已同步到当前 qfq/份额/分类版本。"""
        from pentad.finance.marketdata import changes

        return changes.mark_derived_synced(get_conn(), repaired_until).to_dict()

    def share_scale_revision(self) -> str:
        from pentad.finance.marketdata.repositories import shares as shares_repo

        return shares_repo.share_scale_revision(get_conn())

    def data_repair_plan(self) -> dict[str, Any]:
        """运行自检并返回派生数据修复建议（只读）。"""
        from pentad.finance.marketdata import quality

        report = quality.run_self_check(get_conn())
        plan = quality.suggest_repair_plan(report)
        return {**plan, "report": report.to_dict()}
