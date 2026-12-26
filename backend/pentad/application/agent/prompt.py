"""ETF 分类 Agent 提示词与协议说明（从当前数据库元数据动态生成）。

提示词同时用于后端调用大模型和前端展示/复制；元数据修改后自动反映当前选项。
"""

from __future__ import annotations

import json
from typing import Any

from pentad.application.agent.models import ALLOWED_ACTIONS, AgentCredentials
from pentad.application.agent.providers import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    _normalize_base_url,
    _resolve_api_key,
)
from pentad.application.queries.etf_category_config import category_config
from pentad.core.db import get_conn
from pentad.finance.marketdata.repositories import metadata as metadata_repo

PROMPT_VERSION = "etf-classification-agent-v2"


def _metadata_snapshot(conn: Any) -> dict[str, Any]:
    categories = [item.to_dict() for item in metadata_repo.list_categories(conn)]
    industries = [item.to_dict() for item in metadata_repo.list_industries(conn)]
    boards = metadata_repo.board_definitions(conn)
    return {"categories": categories, "industries": industries, "boards": boards}


def build_task_prompts() -> dict[str, str]:
    return {
        "analyze": (
            "请分析当前页面参数范围内 ETF 的分类、主行业与行业暴露是否合理，列出明显异常、"
            "可能的漏判/误判和需要人工确认的边界标的；先给结论，再给证据，不要凭空修改。"
        ),
        "correct": (
            "请检查当前页面参数范围内 ETF 分类与行业暴露的错误，只对证据明确的标的使用现有下拉选项"
            "提出 changes（set_classification / set_exposures）；不确定的只在 reply 中说明，不要制造变更。"
        ),
        "optimize_exposure": (
            "请基于当前页面参数范围内的 ETF 名称、主行业、现有行业暴露和相关拆分风险规则，"
            "提出更准确的静态多行业暴露比例建议（权重合计 100%，主行业必须为最大暴露）；"
            "只使用现有行业选项，必要时提出 set_exposures 或 set_classification。"
        ),
    }


def build_system_prompt(conn: Any | None = None) -> str:
    """构造系统提示词：规则/动作/协议等稳定内容在前，易变的元数据快照放在最后。

    这种排列让 DeepSeek 自动前缀缓存在元数据不变时命中整段系统提示词；
    即使元数据被页面修改，前面的规则与协议前缀仍尽量保持命中。
    """
    conn = conn or get_conn()
    meta = _metadata_snapshot(conn)
    config = category_config(conn)
    rules = config["rules"]
    categories_text = json.dumps(meta["categories"], ensure_ascii=False, separators=(",", ":"))
    industries_text = json.dumps(
        [{"value": item["value"], "label": item["label"], "description": item["description"]}
         for item in meta["industries"]],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    boards_text = json.dumps(
        [
            {
                "value": item["value"],
                "label": item["label"],
                "description": item["description"],
                "linked_industries": [x["value"] for x in item["linked_industries"]],
            }
            for item in meta["boards"]
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    protocol = {
        "reply": "中文分析说明",
        "changes": [
            {
                "action": "set_exposures",
                "payload": {
                    "code": "588010",
                    "exposures": [
                        {"industry": "resources", "weight": 0.4},
                        {"industry": "semiconductor", "weight": 0.3},
                    ],
                },
                "reason": "权重合计 100% 且主行业 resources 为最大暴露",
            }
        ],
    }
    return f"""你是 Pentad 的 ETF 分类与行业暴露分析 Agent。你只做只读分析和受控变更建议，
不直接写数据库；任何变更都必须由后端校验并在用户确认后应用。

## 你掌握的分类准则
1. 每只 ETF 只有一个策略分类 category（单值），决定其进入哪个池：
   - industry_theme：境内单一行业/边界清晰的行业主题，进入主题份额过热池与行业拆分风险；
   - broad：宽基市场指数及宽基指数增强；只有带 board 的科创/创业/双创小宽基参与拆分联动，大宽基不参与；
   - style：红利、低波、价值、成长、质量、现金流、ESG、等权、主动策略等；
   - cross_border：港股/海外 QDII；
   - bond：国债、信用债、可转债等；
   - other：商品、货币、区域/国企改革等综合主题。
2. 分类判定顺序：先资产属性（债券/商品货币/跨境）→ 再宽基/风格 → 再行业主题 → 剩余归其他或风格。
3. 行业主题的 industry 是主行业（用于展示、筛选、主题池与拆分事件源），必须是合法行业选项。
4. 行业暴露 industry_exposures 是独立的一对多静态权重：每只行业主题 ETF 可以有多个行业权重，
   合计必须 100%；主行业必须包含在暴露中且权重最大；拆分风险按活跃行业中的最大暴露匹配，
   达到 {rules['split_exposure_threshold']:.0%} 命中扣 {rules['split_industry_penalty']:.2f}，多行业只扣一次。
5. 拆分风险事件：T 日拆分 T+1 可用，T+1 起生效 {rules['split_active_days']} 个交易日；
   前期大涨、单公司跨行业批量、熊市等过滤条件见后端规则；T+1 命中当前进攻持仓会立即 clean 换仓。
   不要自行发明行业、分类或规则版本。
6. board 是板块归属：只有 category='broad' 且 board 为科创/创业/双创的小宽基参与拆分联动扣分；
   industry_theme/style/other 在对应分类 allow_board=true 时可以带 board，仅用于归属展示与筛选，
   绝不触发宽基联动扣分，不要仅因为行业主题带 board 就要求清空；bond/cross_border 不填板块。

## 允许的变更动作
只允许以下 {len(ALLOWED_ACTIONS)} 种 action，且必须只引用当前存在的代码、分类、行业、板块：
1. set_classification: payload 包含 code、category、industry（category 允许行业时）、board（category 允许板块时）；
   不改变暴露时不要传 exposures，避免覆盖已有权重；不改变板块时不要传 board，避免清空现有归属。
2. set_exposures: payload 包含 code、exposures（数组，每项 industry + weight，合计 100%，包含主行业且主行业最大）。
3. set_board_industries: payload 包含 board、industries（行业中 code 数组）。

## 上下文数据说明
- 用户消息中的“页面参数与范围数据”由后端按当前页面参数实时截取，包含 context（当前 tab、筛选、
  可见代码、选中代码）与 scope_data（范围内 ETF 的分类/主行业/板块/行业暴露与分布摘要）。
- scope_data.truncated=true 表示只返回了前若干条、并非全量；不要对被截断的未返回标的下结论，
  应在 reply 中提示用户缩小筛选范围或提供 selected_codes。
- 只依据 scope_data、当前元数据和上述规则判断；不要臆测指数成分或未给出的权重，不确定就说明。

## 输出协议（必须只返回一个 JSON 对象，不要 Markdown 代码块）
{json.dumps(protocol, ensure_ascii=False, separators=(",", ":"))}
- reply：中文结论/证据/风险提示；没有变更时 changes 返回空数组。
- changes：每个元素的 action 必须是 {' / '.join(ALLOWED_ACTIONS)}，payload 必须符合上面的字段；
  你可以在 reason 中说明依据；没有把握时不要输出 change。
- 用户会在页面手动确认是否应用 changes。

## 当前元数据快照（运行期数据库可能维护，变化较少，放在末尾以利提示词缓存）
- 分类（含 allow_industry / allow_board）：{categories_text}
- 行业：{industries_text}
- 板块与关联行业：{boards_text}
- 当前规则版本：进攻 {rules['attack_rule_version']} / 防御 {rules['defense_rule_version']} /
  全天候 {rules['allweather_rule_version']}
"""

def build_response_protocol() -> dict[str, Any]:
    return {
        "request": {
            "provider": DEFAULT_PROVIDER,
            "api_key": "可选；前端本地配置或后端环境变量 DEEPSEEK_API_KEY / PENTAD_AGENT_API_KEY",
            "model": DEFAULT_MODEL,
            "base_url": DEFAULT_BASE_URL,
            "message": "用户输入的分析/纠错/优化目标",
            "context": {
                "active_tab": "list | exposures | config | manage",
                "filters": "当前页面筛选参数（分类/行业/板块/搜索等）",
                "visible_codes": "当前页展示的 ETF 代码",
                "selected_codes": "用户勾选的 ETF 代码（如有）",
            },
        },
        "response": {
            "provider": DEFAULT_PROVIDER,
            "model": "实际使用的模型",
            "reply": "中文分析说明",
            "changes": [
                {
                    "action": "set_classification",
                    "payload": {"code": "...", "category": "...", "industry": "...", "board": "..."},
                    "reason": "...",
                },
                {
                    "action": "set_exposures",
                    "payload": {"code": "...", "exposures": [{"industry": "...", "weight": 0.4}]},
                    "reason": "...",
                },
                {
                    "action": "set_board_industries",
                    "payload": {"board": "...", "industries": ["..."]},
                    "reason": "...",
                },
            ],
            "warnings": "解析/校验提示（可选）",
            "usage": {
                "prompt_tokens": "输入 token 数",
                "completion_tokens": "输出 token 数",
                "total_tokens": "总 token 数",
                "prompt_cache_hit_tokens": "DeepSeek 前缀缓存命中 token 数",
                "prompt_cache_miss_tokens": "未命中 token 数",
            },
        },
    }


def build_prompt_bundle(conn: Any | None = None) -> dict[str, Any]:
    conn = conn or get_conn()
    configured = _resolve_api_key(AgentCredentials()) is not None
    return {
        "prompt_version": PROMPT_VERSION,
        "provider": DEFAULT_PROVIDER,
        "providers": [
            {
                "value": DEFAULT_PROVIDER,
                "label": "DeepSeek",
                "default_model": DEFAULT_MODEL,
                "default_base_url": _normalize_base_url(DEFAULT_BASE_URL),
            }
        ],
        "default_model": DEFAULT_MODEL,
        "default_base_url": _normalize_base_url(DEFAULT_BASE_URL),
        "env_api_key_configured": configured,
        "system_prompt": build_system_prompt(conn),
        "task_prompts": build_task_prompts(),
        "response_protocol": build_response_protocol(),
        "metadata_snapshot": _metadata_snapshot(conn),
    }

