"""日K网格工作台参数与规则常量(唯一规则事实来源)。

定位: 人选择"哪段行情值得参考"(定价区间), 程序只负责"线画在哪里、每次买卖多少",
再用"回放开始日"之后的行情检验 —— 绝不反过来挑最赚钱的线。

规则出处(逐条对应需求文本):
  1) 定价: 取区间可交易日最低价的 10 分位 L、最高价的 90 分位 H(线性插值);
     以区间末收盘 A 为锚, 格距 d=(H−L)×宽度系数÷格数, 对齐最小报价单位;
     N 格时从 A−N/2×d 到 A+N/2×d 共 N+1 条线。
  2) 样本门槛: <30 根不出线; 30~119 根只给 4 格系数 1 的参考方案;
     ≥120 根且价格口径连续才比较 4/6/8 格 × 0.8/1.1 六种组合。
  3) 仓位: 每档同数量(100 股/份整数倍), 底仓=每档×下方买档数;
     保证买满后仍留 5% 现金、跌到下沿 95% 清仓损失 ≤12%、最弱相邻档
     扣费净利率 ≥0.25%, 取满足的最大整手, 一手都不满足则不出线。
  4) 稳健筛选: 前 25% 估线 → 次 25% 选模板(合格者取回撤最小, 平手取超额高);
     后 50% 再等分三段独立起账, 每段只用段前数据重估线与仓位, 段内冻结。
     段内判据见 SEG_* 常量; 趋势排除见 TREND_* 常量。
  5) 回放: 首个可成交开盘须在锚价 ±1 格内且资金够; 建仓当日不再交易;
     其后每天只看上次成交档的相邻两档, 最多成交一档, 必须严格穿线;
     开盘已越线按开盘价, 同日上下都穿且先后不明则跳过; T+1;
     停牌/一字板不成交; 越界不加档、不强平。

参数口径说明:
  - tick 取最小报价单位: 股票 0.01 元, ETF 0.001 元;
  - 格距取整用"向下取整到 tick"(而非四舍五入): 保证 N 格总宽不超过参考波幅,
    且与验收样例(波幅 15.18 → 格距 3.79)一致;
  - 基准微调(分红/送转)小于 ADJ_EVENT_TOL 视为价格连续(不足以移动格线),
    只在提示中记录; 超过则按 新前收÷上一收盘 连乘折算到终点口径。
"""

from __future__ import annotations

RULES_VERSION = "grid-v1"
SCHEMA_VERSION = 2  # 2: 前收改用除权除息表/ETF 减法差额核实(1=腾讯前复权比值, 已废)

# ---- 数据 ----
DATA_START = "2016-01-01"  # 按需抓取的默认起点(单次 ≤650 根, 分块请求)
TENCENT_MIRRORS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
)
TENCENT_CHUNK_DAYS = 850  # 腾讯单次上限约 640~700 根, 按自然日分块
TENCENT_LIMIT = 650
FETCH_SLEEP_SEC = 0.35  # 腾讯源风控敏感, 须限流
SOURCE_RAW = "腾讯行情·不复权日K"
SOURCE_META = "东财延迟行情·证券信息"
STALE_TRADE_DAYS = 1  # 最新K线落后最近交易日超过该天数即重抓

# ---- 品种与整手模型 ----
LOT = 100  # 沪深 A 股 / 场内 ETF 的最小整手
TICK_STOCK = 0.01
TICK_ETF = 0.001
# 科创板最小 200 股、北交所最小 100 股但报价单位/涨跌幅不同 —— 均不符当前整手模型
UNSUPPORTED_PREFIX = ("4", "8", "9", "688", "689")

# ---- 定价 ----
PCT_LOW = 0.10
PCT_HIGH = 0.90
MIN_BARS_LINES = 30
MIN_BARS_TEMPLATES = 120
# 六种待比较组合: 4/6/8 格 × 系数 0.8/1.1(系数 1 只作 30~119 根的参考方案)
TEMPLATES_SIX: tuple[tuple[int, float], ...] = (
    (4, 0.8),
    (4, 1.1),
    (6, 0.8),
    (6, 1.1),
    (8, 0.8),
    (8, 1.1),
)
TEMPLATE_NEUTRAL: tuple[int, float] = (4, 1.0)
# 稳健失败后的参考方案: 先中性四格, 再按固定顺序(不按回放收益挑线)
FALLBACK_ORDER: tuple[tuple[int, float], ...] = (
    TEMPLATE_NEUTRAL,
    (4, 0.8),
    (4, 1.1),
    (6, 0.8),
    (6, 1.1),
    (8, 0.8),
    (8, 1.1),
)

# ---- 手续费(默认值, 页面可调) ----
CAPITAL = 100_000.0
COMMISSION_BP = 2.5  # 单边佣金(万分之)
MIN_COMMISSION = 5.0  # 每笔最低佣金(元)
SLIPPAGE_BP = 3.0  # 单边滑点(万分之)
STAMP_TAX_STOCK_BP = 5.0  # 股票卖出印花税(万分之)
STAMP_TAX_ETF_BP = 0.0  # ETF 免印花税

# ---- 仓位约束(整手配置) ----
SIZE_RESERVE_RATIO = 0.05  # 买满全部下档后仍须预留的本金比例
SIZE_STRESS_DROP = 0.05  # 压力情景: 下沿再跌 5%(即下沿×0.95)
SIZE_STRESS_LOSS_MAX = 0.12  # 压力情景清仓损失上限(本金占比)
SIZE_MIN_ROUND_NET = 0.0025  # 最弱相邻档往返的扣费净利率下限
SIZE_FLAT_CASH = 0.0  # 闲置现金收益(网格不货币化, 保守取 0)

# ---- 稳健筛选 ----
SEG_EST_RATIO = 0.25  # 前 25%: 估线
SEG_PICK_RATIO = 0.25  # 次 25%: 选模板
SEG_VALIDATE_PARTS = 3  # 后 50% 再等分三段
SEG_NET_MIN = 0.001  # 扣费净收益 ≥0.1%
SEG_EXCESS_MIN = 0.001  # 比同资金同底仓持有多赚 ≥0.1%
SEG_MAXDD_MAX = 0.08  # 收盘最大回撤 ≤8%
SEG_MIN_ROUND_TRIPS = 2  # 至少两轮完整往返
SEG_TRADABLE_RATIO_MIN = 0.70  # 可交易日占比 ≥70%
SEG_AMBIGUOUS_MAX = 0.25  # 双向穿线无法判断先后的天数 ≤可交易日(扣建仓日)×25%

# ---- 趋势排除(稳健估线) ----
TREND_MEDIAN_DIFF_RATIO = 0.72  # 首尾各 20% 收盘中位数之差 > 波幅×0.72 → 不作稳健
TREND_END_OUT_RATIO = 0.25  # 末收盘超出 [L,H] 达波幅×0.25 以上 → 不作稳健
TREND_TAIL_RATIO = 0.20  # 首尾取样比例

# ---- 断点与跳空 ----
GAP_STOCK = 0.08  # 股票隔夜跳空核实阈值
GAP_ETF = 0.05  # ETF 隔夜跳空核实阈值
ADJ_EVENT_TOL = 0.005  # 前收基准变化 ≥0.5% 才算"事件"(否则视为价格连续)
ADJ_NOISE_MIN = 0.0015  # 复权比噪声下限(报价精度导致的比值抖动)

# ---- 回放 ----
REPLAY_ENTRY_GRID_TOL = 1.0  # 首个可成交开盘须在锚价 ±该倍数格距内
REPLAY_MAX_FILL_PER_DAY = 1
# ---- 止损(可选, 原设计为"越界不加档不强平"; 关闭时保持原口径) ----
# 实证(_tmp_grid_stop.py, 6 标的 × 滚动窗口 64 样本): 跌破下沿线 5% 止损把 5 分位
# 尾部亏损从 −19.5% 压到 −11.7%、最差回撤从 33.9% 降到 14.6%, 均值收益 2.14%→2.53%;
# 本金浮亏止损几乎不触发(仓位不重、闲置现金摊薄), 不作默认。
STOP_MODES = {"none": "不止损(越界不加档不强平)", "line": "跌破下沿线止损", "capital": "本金浮亏止损"}
STOP_MODE_DEFAULT = "line"
STOP_LINE_PCT = 0.05  # line 模式: 收盘 < 最下档线 ×(1−5%)
STOP_CAPITAL_PCT = 0.12  # capital 模式: 浮亏达本金 12%
STOP_PCT_CHOICES = (0.03, 0.05, 0.08, 0.10, 0.12, 0.15, 0.20)
EPS = 1e-9
