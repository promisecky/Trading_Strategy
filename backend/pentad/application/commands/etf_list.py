"""ETF 清单同步：定期刷新在册 ETF 并标记长期缺席标的退市。"""

from __future__ import annotations

from typing import Any

from pentad.application.runtime.tasks import Report
from pentad.finance.marketdata_api import MarketDataWriter


class RefreshEtfList:
    """ETF 清单刷新用例：唯一写入口是 `MarketDataWriter.refresh_universe`。"""

    def __init__(self, market: MarketDataWriter) -> None:
        self.market = market

    def run(self, report: Report = None) -> dict[str, Any]:
        if report:
            report("刷新 ETF 清单")
        return self.market.refresh_universe()
