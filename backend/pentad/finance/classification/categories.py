"""ETF 分类、行业与宽基板块的枚举定义（运行期不含分类规则引擎）。

分类数据本身是静态清单 `etf_categories_static.csv`，本模块只提供枚举、标签与
宽基板块联动的映射定义，供数据库迁移、读模型和拆分风险规则共用。
"""

from __future__ import annotations

CATEGORIES: tuple[dict[str, str], ...] = (
    {
        "value": "industry_theme",
        "label": "行业主题",
        "description": "境内行业/主题股票型 ETF，纳入主题份额过热因子",
    },
    {
        "value": "broad",
        "label": "宽基",
        "description": "沪深300/中证500/创业板指等宽基指数 ETF",
    },
    {
        "value": "style",
        "label": "风格策略",
        "description": "红利、低波、价值、成长、指数增强等风格/策略 ETF",
    },
    {
        "value": "cross_border",
        "label": "跨境",
        "description": "港股、美股、日经等跨境 ETF",
    },
    {
        "value": "bond",
        "label": "债券",
        "description": "国债、信用债、可转债等债券型 ETF",
    },
    {
        "value": "other",
        "label": "其他",
        "description": "商品、货币及其他未归入上述类别的 ETF",
    },
)

CATEGORY_VALUES = tuple(item["value"] for item in CATEGORIES)
CATEGORY_LABELS = {item["value"]: item["label"] for item in CATEGORIES}
DEFAULT_CATEGORY = "other"
INDUSTRY_THEME = "industry_theme"
BROAD = "broad"


INDUSTRIES: tuple[dict[str, str], ...] = (
    {
        "value": "semiconductor",
        "label": "半导体/芯片",
        "description": "半导体、芯片、集成电路、存储等",
    },
    {
        "value": "communication",
        "label": "通信",
        "description": "通信、5G、光模块、电信运营等",
    },
    {
        "value": "electronics",
        "label": "电子/消费电子",
        "description": "电子、消费电子、面板、元件等",
    },
    {
        "value": "computer",
        "label": "计算机/人工智能",
        "description": "人工智能、算力、软件、计算机、云计算、信创、数字经济等",
    },
    {
        "value": "technology",
        "label": "科技/TMT",
        "description": "综合科技、TMT、信息技术等",
    },
    {
        "value": "new_energy",
        "label": "新能源/光伏",
        "description": "新能源、光伏、储能、电池、碳中和、低碳等",
    },
    {
        "value": "defense",
        "label": "军工/国防",
        "description": "军工、国防、航空航天、卫星等",
    },
    {
        "value": "healthcare",
        "label": "医药/医疗",
        "description": "医药、医疗、生物、创新药、器械等",
    },
    {
        "value": "consumer",
        "label": "消费",
        "description": "消费、食品饮料、酒、家电、旅游等",
    },
    {
        "value": "finance",
        "label": "金融",
        "description": "金融、证券、券商、银行、保险等",
    },
    {
        "value": "resources",
        "label": "有色/周期",
        "description": "有色、稀有金属、稀土、黄金、煤炭、石油、化工、钢铁、材料等",
    },
    {
        "value": "manufacturing",
        "label": "高端制造",
        "description": "机械、机器人、工业母机、电网设备、智能制造等",
    },
    {
        "value": "auto",
        "label": "汽车",
        "description": "汽车、智能汽车、智能驾驶、汽车零部件等",
    },
    {
        "value": "media",
        "label": "传媒/游戏",
        "description": "传媒、游戏、影视、动漫、VR 等",
    },
    {
        "value": "agriculture",
        "label": "农业",
        "description": "农业、粮食、养殖、畜牧、种业等",
    },
    {
        "value": "utilities",
        "label": "公用事业",
        "description": "电力、公用、绿电、环保、水务等",
    },
    {
        "value": "infrastructure",
        "label": "基建/地产/交运",
        "description": "基建、地产、建筑、建材、物流、航运、船舶等",
    },
    {
        "value": "other",
        "label": "其他/综合",
        "description": "暂未细分或综合主题（不参与行业拆分降权）",
    },
)

INDUSTRY_VALUES = tuple(item["value"] for item in INDUSTRIES)
INDUSTRY_LABELS = {item["value"]: item["label"] for item in INDUSTRIES}
INDUSTRY_OTHER = "other"

# 宽基联动：只有成分偏向特定板块的宽基才关联行业拆分的降权。
BOARDS: tuple[dict[str, str], ...] = (
    {
        "value": "star",
        "label": "科创板宽基",
        "description": "科创50/100/200/综指等，关联半导体、计算机/AI、电子、医药、高端制造",
    },
    {
        "value": "chinext",
        "label": "创业板宽基",
        "description": "创业板指/50/综/大盘等，关联新能源、通信、计算机/AI、电子、医药、高端制造、金融、传媒",
    },
    {
        "value": "star_chinext",
        "label": "双创宽基",
        "description": "双创50/科创创业等，关联科创板宽基与创业板宽基行业并集",
    },
)

BOARD_VALUES = tuple(item["value"] for item in BOARDS)
BOARD_LABELS = {item["value"]: item["label"] for item in BOARDS}
# board 字段作为板块归属可展示的类别；bond/cross_border 的“科创债”等不算科创板梯队。
BOARD_AFFILIATION_CATEGORIES = (BROAD, INDUSTRY_THEME, "style", "other")
# 只有宽基 ETF 的 board 触发宽基联动降权；行业主题/风格 ETF 只记录归属，不重复扣分。
BOARD_PENALTY_CATEGORIES = (BROAD,)

# 宽基不是单一行业，这里维护“宽基 → 可能受拆分风险影响的行业集合”。
# 变更行业映射时必须同步复盘相关历史并升级进攻规则版本。
BOARD_LINKED_INDUSTRIES: dict[str, tuple[str, ...]] = {
    "star": (
        "semiconductor",
        "computer",
        "electronics",
        "healthcare",
        "manufacturing",
    ),
    "chinext": (
        "new_energy",
        "communication",
        "computer",
        "electronics",
        "healthcare",
        "manufacturing",
        "finance",
        "media",
    ),
    "star_chinext": tuple(
        dict.fromkeys(
            (
                "semiconductor",
                "computer",
                "electronics",
                "healthcare",
                "manufacturing",
                "new_energy",
                "communication",
                "finance",
                "media",
            )
        )
    ),
}


def board_label(value: str | None) -> str | None:
    if value is None:
        return None
    return BOARD_LABELS.get(str(value), str(value))


def board_linked_industries(value: str | None) -> tuple[str, ...]:
    if value is None:
        return ()
    return BOARD_LINKED_INDUSTRIES.get(str(value), ())


def industry_label(value: str | None) -> str | None:
    if value is None:
        return None
    return INDUSTRY_LABELS.get(str(value), str(value))
