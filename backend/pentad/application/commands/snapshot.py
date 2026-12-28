"""盘中 snapshot：统一 60 秒周期内抓取一批行情，同一批数据写入宏观、排名与策略 preview。

只由交易时段定时任务触发；一次只抓一批实时行情，宏观、进攻/防御排名与策略 preview
全部消费同一批行情，并以同一个行情时间 `quote_as_of` 落入 snapshot 表。只写
`fact_macro_intraday` / `today_snapshot` 等快照表，不写任何 official 事实表。
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, Callable, Optional

from pentad.core.db import get_conn
from pentad.finance.allweather.api import AllWeatherAPI, PreviewRequest
from pentad.finance.allweather.data.store import ATTACK_CASH, PURE_ATTACK, PURE_DEFENSE
from pentad.finance.api import MarketDataAPI
from pentad.finance.calendar.api import CalendarAPI
from pentad.finance.rankings.build import build_intraday_rankings
from pentad.finance.today.data import repo as today_repo
from pentad.finance.today.data.store import save_snapshot
from pentad.finance.today.sampling import intraday

Report = Optional[Callable[[str], None]]

INDEX_CODE = "000300"


def _in_window(now: datetime) -> bool:
    hm = (now.hour, now.minute)
    return (9, 15) <= hm < (15, 5) and not ((11, 30) <= hm < (13, 0))


class CaptureIntradaySnapshot:
    """盘中快照用例：每个 60 秒周期一次抓取、同批组装、同批落快照。"""

    def __init__(
        self,
        calendar: CalendarAPI,
        market: MarketDataAPI,
        allweather: AllWeatherAPI,
    ) -> None:
        self.calendar = calendar
        self.market = market
        self.allweather = allweather

    def run(
        self,
        now: datetime | None = None,
        report: Report = None,
    ) -> dict[str, Any]:
        """执行一轮盘中快照；非交易日、非窗口或行情为空时跳过，不写任何表。"""
        moment = now or datetime.now()
        day = moment.date().isoformat()
        if not self.calendar.is_trading_day(day):
            return {"skipped": True, "reason": "非交易日"}
        if not _in_window(moment):
            return {"skipped": True, "reason": "不在采样窗口"}

        codes = list(dict.fromkeys([*self.market.active_codes(), INDEX_CODE]))
        if report:
            report(f"抓取实时行情 {len(codes)} 只")
        quotes = self.market.quotes(codes, timeout=8.0)
        if not quotes:
            return {"skipped": True, "reason": "实时行情为空"}

        conn = get_conn()
        macro = intraday.compute(conn, now=moment, force=True, quotes=quotes)
        if report:
            report(f"宏观 breadth60={macro.get('breadth60')}")

        live_quotes = {
            code: quote
            for code, quote in quotes.items()
            if str((quote or {}).get("time") or "").startswith(day)
        }
        quote_as_of = str(macro.get("quote_as_of") or "").strip()
        snapshot_at = quote_as_of or moment.strftime("%Y-%m-%d %H:%M:%S")
        ranking_updated = False
        if live_quotes:
            attack, defense = build_intraday_rankings(conn, day, live_quotes, macro=macro)
            save_snapshot(conn, "ranking_attack", day, snapshot_at, attack)
            save_snapshot(conn, "ranking_defense", day, snapshot_at, defense)
            ranking_updated = True
            if report:
                report(f"盘中排名 attack={len(attack['rows'])} defense={len(defense['rows'])}")
        else:
            attack_snapshot = today_repo.latest(conn, "ranking_attack", day)
            defense_snapshot = today_repo.latest(conn, "ranking_defense", day)
            attack = attack_snapshot["payload"] if attack_snapshot else None
            defense = defense_snapshot["payload"] if defense_snapshot else None

        request = PreviewRequest.from_payloads(
            day,
            market=macro,
            attack_payload=attack,
            defense_payload=defense,
            quotes=live_quotes,
        )
        preview = self.allweather.preview(request)
        save_snapshot(conn, today_repo.PREVIEW_KIND, day, snapshot_at, preview.to_dict())
        pure_attack_preview = self.allweather.preview(
            replace(request, strategy=PURE_ATTACK)
        )
        save_snapshot(
            conn,
            today_repo.PURE_ATTACK_PREVIEW_KIND,
            day,
            snapshot_at,
            pure_attack_preview.to_dict(),
        )
        # 伴生策略盘中预估共用同一批行情与排名：纯防守（强制熊）与牛攻熊空（原始危险象限+现金）
        peer_previews = {}
        for strategy, kind in (
            (PURE_DEFENSE, today_repo.PURE_DEFENSE_PREVIEW_KIND),
            (ATTACK_CASH, today_repo.ATTACK_CASH_PREVIEW_KIND),
        ):
            peer = self.allweather.preview(replace(request, strategy=strategy))
            save_snapshot(conn, kind, day, snapshot_at, peer.to_dict())
            peer_previews[strategy] = peer
        if report:
            report(
                "策略 preview="
                f"{preview.status} pure_attack={pure_attack_preview.status}"
                f" pure_defense={peer_previews[PURE_DEFENSE].status}"
                f" attack_cash={peer_previews[ATTACK_CASH].status}"
            )
        return {
            "trade_date": day,
            "as_of": snapshot_at,
            "macro": macro,
            "ranking_updated": ranking_updated,
            "strategy_status": preview.status,
            "pure_attack_status": pure_attack_preview.status,
            "pure_defense_status": peer_previews[PURE_DEFENSE].status,
            "attack_cash_status": peer_previews[ATTACK_CASH].status,
        }
