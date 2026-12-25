"""个股和组合策略的手动任务说明。"""

STRATEGY_JOBS = {
    "value_fetch_data": {
        "label": "价值回归-拉取个股数据",
        "exclusive": False,
        "defaults": {},
        "data_flow": [
            {"step": "fetch", "text": "候选宇宙预筛(市值≥300亿+PE>0+非地产) → 逐只拉 K线/分红/ROE/PE"},
            {"step": "write", "text": "value_* 表缓存, 断点续传(已有K线跳过)"},
        ],
    },
    "value_rebuild_pool": {
        "label": "价值回归-重建股票池",
        "exclusive": False,
        "defaults": {},
        "data_flow": [
            {"step": "derive", "text": "以最新K线日为 as-of, 七道门 point-in-time 判定"},
            {"step": "write", "text": "value_pool 落库(季度首日由定时/手动触发)"},
        ],
    },
    "value_upgrade_kline": {
        "label": "价值回归-升级K线(RAW+HFQ双价迁移)",
        "exclusive": True,
        "defaults": {},
        "data_flow": [
            {"step": "fetch", "text": "为缺 HFQ 价的存量个股重拉 RAW+HFQ 双价全量K线 + 每笔分红(NaT修复)"},
            {"step": "write", "text": "不变量校验(复权比≥1且单调不减)后覆盖写入, 幂等可断点续传"},
        ],
    },
    "bottom_update": {
        "label": "寻底策略-更新双指数",
        "exclusive": False,
        "defaults": {},
        "data_flow": [
            {"step": "fetch", "text": "中证官网 H00300 全收益增量(直连优先/代理兜底) + 申万 807240 二级债基类别全量"},
            {"step": "write", "text": "bottom_index 双列 COALESCE upsert(按交易日历过滤假日重复行)"},
        ],
    },
    "portfolio_update": {
        "label": "组合策略 · 更新行情",
        "exclusive": False,
        "defaults": {},
        "data_flow": [{"step": "fetch", "text": "检查缺口并补齐 R22、V10 组合行情"}],
    },
    "quad_update": {
        "label": "四标的-拉取行情与估值",
        "exclusive": False,
        "defaults": {"full": False},
        "data_flow": [
            {"step": "fetch", "text": "腾讯日K(原始价+后复权) + 跟踪指数(中证官网/东财), 月频 PB(乐咕)"},
            {"step": "derive", "text": "切段估仿射系数 → 分红/份额折算事件 → 重建等比全收益"},
            {"step": "write", "text": "quad_kline / quad_event / quad_valuation; full=true 时额外跑价格体检"},
        ],
    },
}
