"""全天候决策原因与数据提示的中文文案。

只做展示映射，不参与任何策略计算。
"""

from __future__ import annotations

from typing import Any

REASON_TEXT: dict[str, str] = {
    "initial_buy": "首次建仓",
    "initial_hold": "未到允许建仓日（偶数日），保持现金",
    "attack_rotate": "进攻组合定期轮动",
    "split_clean": "拆分风险命中持仓，立即清理换仓",
    "attack_hold": "未到轮动日，继续持有",
    "defense_enter": "宏观转熊，进入防御",
    "defense_rebalance": "防御组合定期再平衡",
    "defense_hold": "防御状态，继续持有",
    "defense_hold_bull": "宏观转牛，等待允许转攻日退出防御",
    "defense_exit": "宏观转牛，退出防御回到进攻",
    "cash_enter": "宏观转熊，清仓保持现金",
    "bear_cash_hold": "熊市空仓，等待转牛",
    "overlay_adjust": "进攻暴露风控调整",
    "blocked_macro_missing": "宏观数据不足，暂不操作",
    "blocked_unknown_state": "组合状态异常，暂不操作",
    "blocked_attack_ranking_missing": "进攻排名缺失，暂不操作",
    "blocked_attack_ranking_empty": "进攻候选为空，暂不操作",
    "blocked_attack_rank_gap": "进攻排名不连续，暂不操作",
    "blocked_price_missing": "目标标的缺少可成交价格，暂不操作",
    "blocked_calendar_missing": "交易日历缺少该日期",
    "blocked_state_missing": "缺少上一交易日断点",
}

NOTE_TEXT: dict[str, str] = {
    "prices_stale": "部分价格不是当日行情，使用最近收盘估值",
    "target_price_missing": "部分目标买入缺少当日价格，未生成交易",
    "macro_carried": "宏观沿用最近已确认值",
    "defense_empty_treasury": "防御候选为空，按规则配置 100% 国债",
    "defense_missing_treasury": "防御明细缺失，按规则配置 100% 国债",
}


def reason_text(code: str | None) -> str:
    if not code:
        return "—"
    if code in REASON_TEXT:
        return REASON_TEXT[code]
    if code.startswith("blocked_"):
        return f"数据不足（{code}）"
    return code


def _note_text(code: str) -> str:
    if code.startswith("ranking_carried:"):
        return f"排名沿用最近已结算日（{code.split(':', 1)[1]}）"
    return NOTE_TEXT.get(code, code)


def warnings_from_note(note: str | None, extra_codes: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """把逗号分隔的 data_note 与额外提示转成去重后的 {code,text}。"""
    codes = [part.strip() for part in (note or "").split(",") if part.strip()]
    codes.extend(extra_codes)
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for code in codes:
        if code in seen:
            continue
        seen.add(code)
        out.append({"code": code, "text": _note_text(code)})
    return out
