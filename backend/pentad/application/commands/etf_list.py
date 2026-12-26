"""ETF 清单同步：定期刷新在册 ETF 并标记长期缺席标的退市。"""

from __future__ import annotations

from typing import Any

from pentad.application.runtime.tasks import Report
from pentad.finance.api import MarketDataAPI


class RefreshEtfList:
    def __init__(self, market: MarketDataAPI) -> None:
        self.market = market

    def run(self, report: Report = None) -> dict[str, Any]:
        if report:
            report("刷新 ETF 清单")
        return self.market.refresh_universe()
