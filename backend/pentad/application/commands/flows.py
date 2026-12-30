"""份额流量刷新用例：`etf_flow_daily` 的唯一写入口（TaskRunner 串行、幂等）。

探索性研究功能：手动触发（运维/份额页面按钮），不进定时链、不参与结算。
full=True 全量重建（约 1 分钟），默认增量（从已存最大日期续算，秒级）。
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from pentad.core.db import get_conn
from pentad.finance.marketdata_api import EtfFlowsWriter

Report = Optional[Callable[[str], None]]


class RefreshEtfFlows:
    """重算全市场 ETF 日度净申赎物化表。

    业务作用：为 /flows 份额页面提供查询底表；份额 T+1 发布，日常每天增量一次即可。
    输入：full=全量重建；end=统计截止日（默认不限）。
    输出：{"mode", "from", "rows"} 刷新回执。
    副作用：仅经 `EtfFlowsWriter.refresh` upsert etf_flow_daily（唯一写入口）；
    不触碰 L1、官方表与 snapshot。
    失败：sqlite3.Error 直接抛出，由 TaskRunner 记录为任务失败。
    实现落点：`marketdata/flows.py`。
    """

    def __init__(self, flows_writer: EtfFlowsWriter) -> None:
        self.flows_writer = flows_writer

    def run(self, full: bool = False, end: str | None = None, report: Report = None) -> dict[str, Any]:
        return self.flows_writer.refresh(get_conn(), full=full, end=end, report=report)
