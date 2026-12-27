"""把入场依据、风险预算、排单和成交拆开。2026-07-30 科创有信号仍可能无法买到。
信号只取当日可见输入，次日价格只在成交核对阶段出现。"""

from __future__ import annotations

from portfolio.analysis.focus.domestic.history import BOND, GOLD
from portfolio.analysis.focus.profiles import HALF_MONTH
from portfolio.analysis.focus.refine import BUY, INCOME, SMALL, TECH, WEEK
from portfolio.v10.analysis.leader import Leader
from portfolio.v10.analysis.model import TERMS, Replay
from portfolio.v10.analysis.r32 import Candidate
from portfolio.v10.analysis.watch import observation


def _equity(r: Replay, c: str, d: str, buy: bool) -> str:
    row = r.evidence.get((c, d), {})
    labels = {
        "price_position": "价格位置",
        "volume_ratio": "量比",
        "share_prob": "份额评分",
        "shares_delta_yi": "滞后份额变化（亿份）",
    }
    items = [f"{name} {row[k]:.4g}" for k, name in labels.items() if row.get(k) is not None]
    if buy and isinstance(r, Candidate):
        items.append("主仓上限 50%，再按波动率与信号强度缩减")
    elif buy and isinstance(r, Leader):
        confirm = (
            "科创预热前独立交易"
            if d < r.tech_start
            else ("近5日科创原始信号确认" if c == SMALL else "近10日小盘原始信号确认")
        )
        items.append(confirm + "，主仓上限 50%，按波动率缩减")
    elif buy:
        days = r.calendar[: r.calendar.index(d) + 1]
        if c == SMALL and d < r.tech_start:
            items.append("科创仍在预热，上限 20%")
        else:
            other = SMALL if c == TECH else TECH
            events = r.raw_tech if c == SMALL else r.assets[SMALL].events[r.pool[SMALL]]
            window = HALF_MONTH if c == TECH else WEEK
            last = next((t for t in reversed(days[-window:]) if events.get(t) == BUY), None)
            if last:
                cap = "30%" if last in days[-WEEK:] else "20%"
                items.append(f"{other} 在 {last} 出现原始买点，入场上限 {cap}")
            else:
                items.append("近五日无科创原始买点，独立入场上限 10%")
    return "，".join(items) + "。"


def signal_detail(r: Replay, c: str, d: str, side: str) -> str:
    close = r.assets[c].bars[d]["close"]
    seen = f"{d} 收盘 {close:.3f} 元。"
    if isinstance(r, Leader) and (c.endswith("+") or (c == GOLD and (c, d) in r.reasons)):
        return seen + r.reasons[c, d]
    if c == BOND and isinstance(r, Candidate):
        return seen + r.reasons[c, d]
    if c == BOND:
        return seen + "到达每 20 个交易日一次的检查日，本账户尚无国债持仓。首次建仓预算为 30%，持有后不按月补仓。"
    if c in (TECH, SMALL):
        return seen + _equity(r, c, d, side == BUY)
    values = observation(r, c, d)
    if c == GOLD:
        rule = "收盘突破上轨才买入" if side == BUY else "收盘触及或跌破下轨，退出持仓"
        return seen + f"本日为定期检查日。200 日均线按近 20 日收益波动扩展，{values}。{rule}。"
    if side == BUY:
        return seen + values + "。前十日低收较前六十日高收回落至少 8%，本日收盘突破前三日最高收盘且仍低于 60 日均线。"
    return seen + values + "。收盘回到 60 日均线或跌破前十日盘中最低价时退出。"


def sizing(r: Replay, c: str, d: str, quote: str, buy: bool) -> str:
    f = r.assets[c].features[quote]
    limit = f"{quote} 排单，单笔容量 {f.capacity:,} 份。"
    if not buy:
        return limit + "按持有份数与容量中较小值卖出，余量后续继续排单。"
    budget = r.assets[c].features[d].weight / TERMS.slots
    rule = "波动调整后" if c in (SMALL, TECH, INCOME) else "建仓时"
    attempt = next((x for x in r.book["attempts"] if x["code"] == c and x["signal"] == d), None)
    msg = f"{rule}预算占总资产 {budget:.2%}。"
    if attempt:
        msg += f"扣除资金限制后原预算 {attempt['budget']:,.2f} 元，目标 {attempt['target']:,} 份。"
    if quote != d:
        for v in r.book.get("releases", []):
            if v["code"] == c and v["signal"] == d:
                msg += (
                    f"{v['settled']} 国债卖款补回预算 {v['credit']:,.2f} 元，原目标增加 {v['added']:,} 份，原期限不变。"
                )
    price = "续单沿用原上限与本次保护价较低者" if quote != d else "按收盘价的 105% 向下取到厘"
    return msg + limit + price + "，预留费用后向下取整手。"


def explain_order(r: Replay, order: dict) -> list[str]:
    c, d, side = order["code"], order["signal"], order["action"]
    details = [signal_detail(r, c, d, side), sizing(r, c, d, order["quote"], side == BUY)]
    if "ordered" in order:
        done = order["quantity"] if "price" in order else 0
        text = f"个人回单确认成交 {done:,} / {order['ordered']:,} 份。"
    else:
        bar = r.assets[c].bars.get(order["date"])
        if "price" in order:
            text = f"模拟按下一交易日未复权开盘价 {order['price']:.3f} 元成交。"
        elif bar and side == BUY and bar["open"] > order["limit"]:
            text = f"开盘 {bar['open']:.3f} 元，高于保护价 {order['limit']:.3f} 元，取消买入。"
        else:
            text = "无正常有效开盘、折算或一字行情，本次未成交。"
    if "price" in order:
        text += f"成交金额 {order['price'] * order['quantity']:,.2f} 元，费用 {order['fee']:,.2f} 元。"
    return [*details, text]
