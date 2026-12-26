"""全天候状态机与 S6.4.0 轮动/建仓节点决策（纯函数，不碰价格和目标权重）。"""

from __future__ import annotations

from pentad.finance.allweather.engine.models import (
    ATTACK,
    BEAR,
    CASH,
    DEFENSE,
    Decision,
    EngineState,
)


def decide_day(
    prev_state: EngineState,
    regime: str | None,
    is_due: bool,
    allow_entry: bool,
    *,
    bear_target: str = DEFENSE,
) -> Decision:
    """只回答“今天是否调仓、调到什么状态”，不构建目标、不碰价格。

    本函数就是决策流水线本身：先分持仓，再按顺序提问，命中第一个 return 就干活。
    人话版（与 docs/allweather-rules.md“人话版决策流水线”一一对应）：

        判熊 = 危险象限 且 up10 > 本侧线（进攻 35% / 防御 30%，见 engine/regime.py）

        【进攻】跑 → 换 → 插 → 睡（从头到尾与偶数日无关）
          ① 判熊？        是 → ⚡ 当天切防御，唯一不看日历的路
          ② 换仓日 %6==4？ 是 → 🔁 换票（出清日照常走到这）
          ③ 拆分T+1命中？  是 → ⚠️ 插队换仓（在 step.py 覆盖，不在本函数）
          ④ 都没有        睡 → 持仓随价格漂移

        【防御】守 → 等 → 睡
          ① 判熊？        是 → 换仓日 %6==4 再平衡，否则睡
          ② 非熊+偶数日？  是 → 🏃 切进攻（轮动日必为偶数日，自动包含）
          ③ 都没有        睡 → 顶多提示“宏观转牛，等偶数日”

        【现金】全天候仅历史首日；牛攻熊空熊市常驻
          判熊？是 → 全天候偶数日建防御；牛攻熊空永远睡（bear_cash_hold）
          否     → 偶数日建进攻，奇数日睡

    节点语义（S6.4.0）：
    - `is_due` 是 6 日轮动节点（偏移 4），同状态轮动/防御再平衡只在轮动节点执行；
    - `allow_entry` 是偶数允许建仓/转攻节点，现金建仓与防御转攻只在允许日执行；
    - 进攻遇熊立即转防御（`bear_target=DEFENSE`）或转现金（`bear_target=CASH`）；
    - 临时切换（含 split_clean）不移动后续轮动/建仓节点。
    """
    if regime is None:
        return Decision(prev_state.state, False, "blocked_macro_missing")

    if prev_state.state == CASH:
        # 现金·判熊：牛攻熊空熊市常驻持币，连偶数日也不进（全天候 bear_target=DEFENSE 不命中）
        if regime == BEAR and bear_target == CASH:
            return Decision(CASH, False, "bear_cash_hold")
        # 现金·等日子：非偶数日继续持币
        if not allow_entry:
            return Decision(CASH, False, "initial_hold")
        # 现金·建仓：偶数日按牛熊进进攻/防御
        return Decision(DEFENSE if regime == BEAR else ATTACK, True, "initial_buy")

    if prev_state.state == ATTACK:
        # 进攻①跑：判熊当天切防/清仓，唯一不看日历的路
        if regime == BEAR:
            if bear_target == CASH:
                return Decision(CASH, True, "cash_enter")
            return Decision(DEFENSE, True, "defense_enter")
        # 进攻②换：非熊（含出清日）逢轮动节点重选 TOP5
        if is_due:
            return Decision(ATTACK, True, "attack_rotate")
        # 进攻④睡：③拆分插队由 step.py 在本结果上覆盖为 split_clean
        return Decision(ATTACK, False, "attack_hold")

    if prev_state.state == DEFENSE:
        if regime == BEAR:
            # 防御①守：熊市逢轮动节点再平衡，否则睡
            if is_due:
                return Decision(DEFENSE, True, "defense_rebalance")
            return Decision(DEFENSE, False, "defense_hold")
        # 防御②等：非熊（象限解除或 up10≤30% 出清）只在偶数日切进攻
        if allow_entry:
            return Decision(ATTACK, True, "defense_exit")
        # 防御③睡：奇数日只提示不动
        return Decision(DEFENSE, False, "defense_hold_bull")

    return Decision(prev_state.state, False, "blocked_unknown_state")
