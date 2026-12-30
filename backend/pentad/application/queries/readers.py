"""应用层读模型依赖集合：finance 各子包 Reader 的唯一装配载体。

分层位置（Backend code style SOP §5 / 模块边界守则）：
- finance 工厂函数 `get_*_reader()` 只允许在 `app/composition.py` 调用，
  构造出本文件的 `Readers` 并注入所有查询读模型；
- application 层任何函数/类都不得自行调用 finance 工厂，一律通过传入的
  `Readers` 引用依赖——与 commands 的构造器注入保持同一种调用规范；
- `app.finance.<pkg>` 的内部实现只能出现在 `Readers` 的类型注解（来自 api.py）。

字段全部是只读 Protocol（含不落库的实时计算，如 allweather preview、
ranking 盘中计算）；写入依赖不在此集合内，写用例仍由各 command 显式注入 Writer。
"""

from __future__ import annotations

from dataclasses import dataclass

from pentad.finance.allweather_api import AllWeatherReader
from pentad.finance.calendar_api import CalendarReader
from pentad.finance.classification_api import ClassificationReader
from pentad.finance.macro_api import MacroReader
from pentad.finance.marketdata_api import EtfFlowsReader, MarketDataReader
from pentad.finance.quality_api import QualityReader
from pentad.finance.rankings_api import RankingReader
from pentad.finance.today_api import TodayReader


@dataclass(frozen=True)
class Readers:
    """进程内只读依赖集合；由 composition.build_readers() 一次装配。"""

    calendar: CalendarReader
    market: MarketDataReader
    macro: MacroReader
    rankings: RankingReader
    allweather: AllWeatherReader
    today: TodayReader
    classification: ClassificationReader
    quality: QualityReader
    flows: EtfFlowsReader
