"""定时任务注册表:任务 id → 元信息(label/schedule/purpose/data_flow)。

与 tasks.py 的 start_scheduler 中注册的定时任务一一对应;schedule 为人类可读的
调度描述,data_flow 说明任务运行后拉取/加工/写入什么数据,供前端「定时任务」
页展示,让人一眼看清系统背后在做什么。
"""

from __future__ import annotations

SCHEDULED_DEFS: dict[str, dict] = {
    "portfolio_update": {
        "label": "组合策略 · 行情巡检",
        "schedule": "交易日 08:50、16:50、19:50、21:50、23:50（北京）及启动补跑",
        "purpose": "检查 R22 与 V10 最近收盘，缺口按批补齐，已覆盖不请求行情",
        "data_flow": [
            {"step": "fetch", "text": "双源行情、份额、融资、成交额与分红"},
            {"step": "write", "text": "回放两版历史后原子写入增量"},
        ],
    },
    "realtime_poll": {
        "label": "盘中实时轮询",
        "schedule": "每 30 秒 · 仅交易时段",
        "purpose": "拉取 10 只监控 ETF + 沪深300 指数的实时行情,生成盘中信号快照",
        "data_flow": [
            {"step": "fetch", "text": "腾讯实时行情(价格/涨跌幅/成交量/开高低/昨收)"},
            {"step": "derive", "text": "盘中信号:U型修正量比、量能/方向/份额概率、综合概率、溢价率、价格位置"},
            {"step": "write", "text": "etf_realtime 快照表(保留 7 天)+ 内存最新信号"},
        ],
    },
    "turnover_poll": {
        "label": "盘中成交额轮询",
        "schedule": "每 5 分钟 · 仅交易时段",
        "purpose": "跟踪两市当日累计成交额,U型修正预估全天成交额",
        "data_flow": [
            {"step": "fetch", "text": "腾讯实时行情(上证指数 + 深证成指的成交额)"},
            {"step": "derive", "text": "按交易时段进度 U 型修正 → 全天成交额预估"},
            {"step": "write", "text": "intraday_turnover 表(当日累计 + 预估值)"},
        ],
    },
    "intraday_update": {
        "label": "盘中信号入库",
        "schedule": "每 15 分钟 · 仅交易时段",
        "purpose": "把最新盘中信号写入 etf_daily 当日行,让 K 线图当日可见",
        "data_flow": [
            {"step": "derive", "text": "内存最新信号(不触网)"},
            {"step": "write", "text": "etf_daily 当日行 upsert(OHLC + 因子 + 综合概率)"},
        ],
    },
    "preload_kline": {
        "label": "K线预载",
        "schedule": "工作日 09:00 · 开盘前",
        "purpose": "开盘前把本地库 K 线载入内存缓存,盘中轮询无需触网",
        "data_flow": [
            {"step": "read", "text": "etf_daily 各 ETF 近 60 日 K 线(不触网)"},
            {"step": "write", "text": "内存 K 线缓存,供盘中量比/概率计算使用"},
        ],
    },
    "daily_analysis": {
        "label": "日度分析",
        "schedule": "工作日 15:30 · 收盘后",
        "purpose": "收盘后拉取当日 K 线并跑完整指标链,写入历史日表",
        "data_flow": [
            {"step": "fetch", "text": "腾讯日 K 线(10 只 ETF + 沪深300 指数,前复权 OHLCV)"},
            {"step": "derive", "text": "量能链 volume_ratio→vol_prob、方向链 dir_prob、价格位置、综合概率 V2 四层门控"},
            {"step": "write", "text": "etf_daily 当日行 upsert(份额待份额任务补齐)"},
        ],
    },
    "fetch_sentiment": {
        "label": "市场情绪抓取",
        "schedule": "工作日 16:00 · 收盘后",
        "purpose": "拉取当日两市成交额,供情绪曲线与量比分位",
        "data_flow": [
            {"step": "fetch", "text": "akshare 沪深两市成交额(已入库日期跳过,边拉边写)"},
            {"step": "write", "text": "market_turnover 表"},
        ],
    },
    "fetch_shares": {
        "label": "份额抓取",
        "schedule": "工作日 19:30",
        "purpose": "拉取沪深交易所 T+1 发布的 ETF 份额,计算净申购/赎回",
        "data_flow": [
            {"step": "fetch", "text": "上交所官方接口 + 深交所 akshare 份额(当日未发布自动回溯)"},
            {"step": "derive", "text": "与前一交易日差分 → delta_yi / delta_pct → share_prob"},
            {"step": "write", "text": "etf_daily 份额 4 列写回,并回填日度行的份额"},
        ],
    },
    "fetch_sentiment_night": {
        "label": "晚间融资抓取",
        "schedule": "工作日 21:00",
        "purpose": "融资数据 T+1 晚间发布,二次抓取确保当日数据入库",
        "data_flow": [
            {"step": "fetch", "text": "akshare 两市融资余额 / 净融资买入"},
            {"step": "write", "text": "margin_trading 表"},
        ],
    },
    "sync_calendar": {
        "label": "交易日历同步",
        "schedule": "每周日 20:00",
        "purpose": "同步 A 股交易日历(极少变化,周更即可)",
        "data_flow": [
            {"step": "fetch", "text": "远端 A 股交易日历(历史 + 未来休市安排)"},
            {"step": "write", "text": "trade_calendar 表,供回填/定时任务判定交易日"},
        ],
    },
    "refresh_supply": {
        "label": "一级退出数据刷新",
        "schedule": "每周六 08:00",
        "purpose": "拉取限售解禁/股东减持/新股发行, 支撑「一级退出监测」页",
        "data_flow": [
            {"step": "fetch", "text": "东财限售解禁明细 + 股东减持明细(全量约2分钟) + 新股发行一览"},
            {"step": "write", "text": "unlock_events / reduction_events / ipo_events 三表 upsert"},
        ],
    },
    "cleanup": {
        "label": "实时数据清理",
        "schedule": "每天 02:00",
        "purpose": "定期清理盘中快照,控制数据库体积",
        "data_flow": [
            {"step": "delete", "text": "删除 7 天前的 etf_realtime 快照记录"},
        ],
    },
}

# 四标的策略(价值回归 510300/510500 + 趋势确认 159949/588000)独立定时任务:
# 与 ETF/价值回归/寻底体系隔离, 只在四标的页展示。调度注册在 tasks.py。
QUAD_SCHEDULED_DEFS: dict[str, dict] = {
    "quad_daily_update": {
        "label": "四标的·行情与估值日更",
        "schedule": "工作日 16:20 · 收盘后(启动时落后自动补跑)",
        "purpose": "增量拉取 510300/510500/159949/588000 日K(原始价+后复权)并按事件因子重建全收益; "
        "月频 PB(沪深300/中证500)每 20 天刷新一次, 供估值分位使用",
        "data_flow": [
            {"step": "fetch", "text": "腾讯日K 原始价 + 后复权(增量窗口=末日回看30天) + 跟踪指数(中证官网/东财)"},
            {"step": "derive", "text": "切段估仿射系数 a → hfq−a·raw 台阶差反推分红 dps / 份额折算 → 重建等比全收益"},
            {"step": "write", "text": "quad_kline / quad_event upsert; 月频 PB 写 quad_valuation"},
        ],
    },
    "quad_freshness_guard": {
        "label": "四标的·数据新鲜度巡检",
        "schedule": "工作日 17-23 点每小时 · 共享交易日历",
        "purpose": "核对 4 个标的与最近交易日: 落后即自动追更(16:20 日更失败的兜底), 新鲜时零开销跳过",
        "data_flow": [
            {"step": "read", "text": "trade_calendar 取最近交易日 vs quad_kline 各标的最新日"},
            {"step": "derive", "text": "落后判定 → 触发增量日更; 否则直接返回"},
        ],
    },
}

# 价值回归(个股策略)独立定时任务: 与 ETF 体系隔离, 仅在价值回归页展示,
# 不并入上方 SCHEDULED_DEFS(避免出现在 ETF 定时任务页)。调度注册同样在 tasks.py。
VALUE_SCHEDULED_DEFS: dict[str, dict] = {
    "value_daily_update": {
        "label": "价值回归·个股数据日更",
        "schedule": "工作日 16:30 · 收盘后(启动时落后自动补跑)",
        "purpose": "每日轻量增量更新 618 只候选个股: 仅拉最新K线窗+PE增量(≈10分钟), 完成后同步重建池预览; 分红/ROE 由全量任务覆盖",
        "data_flow": [
            {"step": "fetch", "text": "腾讯最新K线窗(自该股最新日起) + 东财 PE-TTM 增量行"},
            {"step": "write", "text": "value_kline/value_pe 增量 upsert → 失效缓存 + 重建池预览"},
        ],
    },
    "value_freshness_guard": {
        "label": "价值回归·数据新鲜度巡检",
        "schedule": "工作日 16-23 点每小时 · 共享交易日历",
        "purpose": "每小时核对个股数据与交易日历最近交易日: 落后即自动追更(16:30 日更失败/网络抽风/停机错过等场景的兜底), 新鲜时零开销跳过",
        "data_flow": [
            {"step": "read", "text": "trade_calendar(与 ETF 体系共用) 取最近交易日 vs value_kline 最新日"},
            {"step": "derive", "text": "落后判定 → 触发轻量日更+池预览重建; 否则直接返回"},
        ],
    },
    "value_quarterly_rebuild": {
        "label": "价值回归·季度股票池重建",
        "schedule": "工作日 17:00 · 仅季度首个交易日执行",
        "purpose": "1/4/7/10 月第一个交易日以 as-of 数据重跑七道门重建股票池; 其余交易日自动跳过",
        "data_flow": [
            {"step": "read", "text": "交易日历判定当日是否季度月首个交易日"},
            {"step": "derive", "text": "七道门 point-in-time 判定(分红/PE/股息/市值/行业/ROE)"},
            {"step": "write", "text": "value_pool 落库 → 失效缓存并后台重算"},
        ],
    },
}

# 寻底策略(300全收益 vs 二级债基)独立定时任务: 与 ETF/价值回归体系隔离,
# 仅在寻底页展示。调度注册在 tasks.py。
BOTTOM_SCHEDULED_DEFS: dict[str, dict] = {
    "bottom_daily_update": {
        "label": "寻底·双指数日更",
        "schedule": "工作日 16:40 · 收盘后(启动时落后自动补跑)",
        "purpose": "增量拉取沪深300全收益 H00300(中证官网) + 二级债基类别指数 807240(申万), 驱动底部区信号",
        "data_flow": [
            {"step": "fetch", "text": "H00300 增量(直连优先/SS代理兜底, 按年分块避限流) + 807240 全量单请求"},
            {"step": "write", "text": "bottom_index 双列 COALESCE upsert(共享交易日历过滤假日重复行)"},
        ],
    },
    "bottom_freshness_guard": {
        "label": "寻底·数据新鲜度巡检",
        "schedule": "工作日 17-23 点每小时 · 共享交易日历",
        "purpose": "核对双指数最新日与最近交易日: 落后即追更(16:40 日更失败/官网限流等场景兜底), 新鲜时零开销跳过",
        "data_flow": [
            {"step": "read", "text": "trade_calendar 最近交易日 vs bottom_index 最新日"},
            {"step": "derive", "text": "落后判定 → 触发增量日更; 否则直接返回"},
        ],
    },
}
