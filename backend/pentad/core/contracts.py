"""共享参数：广度阈值、防御相关性与权重、国债代码。

策略状态机已从本项目移除；这里只保留 facts/allweather 计算与展示共用的常量。
"""

from __future__ import annotations

BREADTH_THRESHOLD = 0.30
# 危险象限内的短期恐慌出清过滤：10 日均上涨 ETF 占比不高于该阈值时不判熊。
UP_RATIO_MA_WINDOW = 10
UP_RATIO_MA_MIN_PERIODS = 5
PANIC_EXHAUSTION_UP_RATIO = 0.35  # 进攻转入防御：<=35% 不新开防御
PANIC_EXIT_UP_RATIO = 0.30  # 已在防御：<=30% 的更深恐慌才允许退出防御
CORR_CAP = 0.80
EQUITY_WEIGHT = 0.40
TREASURY_CODE = "511010"

# 截面秩最低样本；不足时所有因子中性 0，排名没有区分度。
MIN_RANK_SAMPLE = 20
