"""寻底策略参数与数据源定义。

策略语义(经 2026-10 回测验证, 见 docs 与 _tmp_bottom_cross.py / _tmp_bottom_v2*.py 实验记录):
沪深300全收益指数(H00300)与二级债基类别指数同基日归一化后, 全收益线
跌破债基线且持续 CONFIRM_DAYS 天 → 进入"底部区"; 区内每较上次加仓价
跌 ADD_STEP_PCT% 加仓一次(v2, 优于 v1 的每次重新跌破: 近10年夏普
0.67 vs 0.56, 回撤 -16.4% vs -20.6%, 全期年化 11.79% vs 9.99%, 基日/
滞后敏感性稳健); 连续 GAP_DAYS 天站回债基线上方 → 区结束(卖出)。
卖点实验结论: 原理对称卖点(比率R>=1.15/1.25/exp分位/PE滚动分位)要么
不稳定要么以更深回撤换收益, PE滚动分位卖从不先于区结束触发(增量0),
故维持区结束卖(风险调整最优)。

数据源:
- 权益线: 中证官网 H00300(沪深300全收益指数, 官方口径)。
- 债基线: 申万宏源债券增强基金指数 807240(二级债基类别指数, 2006-12-29 起,
  与万得 885007.WI 同口径类别; 年度收益与公开二级债基均值吻合, 2026 YTD
  +0.79% vs Wind 引用 +0.80%)。纯债指数(中债综合财富)永不触发信号,
  故债基线必须含权益袖仓的类别指数, 不可用纯债替代。
"""

from __future__ import annotations

# ---- 数据源 ----
EQ_CODE = "H00300"
EQ_NAME = "沪深300全收益指数"
EQ_SOURCE = "中证指数官网"
BOND_CODE = "807240"
BOND_NAME = "申万宏源债券增强基金指数(二级债基类别)"
BOND_SOURCE = "申万宏源研究"
CS_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
SW_URL = "https://www.swsresearch.com/insWechatSw/fundIndex/getFundKChartData"
SEED_START_YEAR = 2005  # 权益线种子起点(基日取两线共同首日 2006-12-29)

# ---- 信号参数(实验定稿, 变更需重跑回归) ----
BASE_DATE = "2006-12-29"  # 两线共同首日 = 同基归一基点
CONFIRM_DAYS = 3  # 跌破持续确认天数
GAP_DAYS = 20  # 区内短暂反弹合并容忍 / 区结束确认天数
ADD_STEP_PCT = 5.0  # 区内加仓步长: 较上次加仓价每跌 5% 加一次(v2)
ENTRY_LAG_DAYS = 1  # 信号日收盘知晓 → 次收盘成交(防前视)
ALLOC_PER_ENTRY = 1 / 3  # 每个加仓点投入当前权益的比例(上限可用现金)
IDLE_YIELD_PCT = 2.0  # 空仓现金年化(idle=cash 口径)
RULES_VERSION = "bottom-v2"

TRADING_DAYS_PER_YEAR = 243.5
