"""四标的策略纯计算引擎(无 I/O): 指标 → 点位时点信号 → 回测 → 指标/响应。

无前视三条硬约束:
  1. 信号只用 ≤ 当日收盘的数据: 均线/斜率/确认计数/破线天数全为滚动窗;
  2. PB 分位只用"上一完整自然月"及更早的月度数(次月 1 日生效), 当月值不参与;
  3. 信号在 t 收盘产生, 成交在 t+1 开盘; 买入当日不可卖(T+1)。

规则严格按需求文本 v2(见 quad/config.py 各标的 rule_text):
  估值型(510300): PB 分位 ≤ 买入线 且 收盘上穿 MA250 → 次日开盘满仓;
                  PB 分位 ≥ 卖出线 或 连续 N 日收于 MA250 下方 → 次日开盘清仓。
  估值+确认(510500): 上穿后连续 10 日站稳 MA250 才买; 卖出加浮盈保护
                  (≥trail_arm 激活后自最高收盘回撤 ≥trail_draw)。
  趋势型(159949): 上穿 MA60 + 收盘>MA200 → 连续 3 日站稳(第 3 天仍>MA200)
                  且确认日收盘 ≤ MA60+atr_mult×ATR → 满仓; 破 MA60/浮盈保护/买价×1.5 卖。
  趋势型(588000): 上穿 MA20 + MA200 斜率>0 → 连续 10 日站稳且第 10 天斜率仍>0
                  → 按 min(1, vol_target÷近60日年化波动) 仓位买; 破 MA20/买价×1.5 卖。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from quad.config import SLOPE_LOOKBACK, TRADING_DAYS_PER_YEAR


# ---------------------------------------------------------------- 基础序列
def ma_series(vals: list[float], n: int) -> list[float | None]:
    """滚动均值: ma[t] = mean(vals[t-n+1..t]); 不足 n 根为 None(暖机不出信号)。"""
    out: list[float | None] = [None] * len(vals)
    if n <= 0 or len(vals) < n:
        return out
    s = sum(vals[:n])
    out[n - 1] = s / n
    for i in range(n, len(vals)):
        s += vals[i] - vals[i - n]
        out[i] = s / n
    return out


def slope_series(ma_vals: list[float | None], lookback: int) -> list[float | None]:
    """均线斜率 = ma[t] − ma[t−lookback]; >0 为向上。"""
    out: list[float | None] = [None] * len(ma_vals)
    for i in range(lookback, len(ma_vals)):
        a, b = ma_vals[i], ma_vals[i - lookback]
        if a is not None and b is not None:
            out[i] = a - b
    return out


def pb_state_series(dates: list[str], pb_rows: list[dict]) -> list[dict | None]:
    """把月频 PB 展开成日频状态: 第 M 月使用 <M 的最后一个月末值及其扩展窗分位。

    pb_rows: [{"date": "YYYY-MM-DD", "pb": float}] 升序。分位 = 该值在"截至当月"
    全历史样本中的分位(扩展窗), 因此不存在"用未来样本定分位"的前视。
    """
    if not pb_rows:
        return [None] * len(dates)
    states: list[tuple[str, float, float]] = []  # (月末日期, pb, 分位)
    seen: list[float] = []
    for row in sorted(pb_rows, key=lambda r: r["date"]):
        pb = row.get("pb")
        if pb is None or pb <= 0:
            continue
        seen.append(pb)
        pct = sum(1 for v in seen if v <= pb) / len(seen)
        states.append((row["date"], pb, pct))
    out: list[dict | None] = []
    j = 0
    cur: dict | None = None
    for d in dates:
        month = d[:7]
        while j < len(states) and states[j][0][:7] < month:
            cur = {"asof": states[j][0], "pb": states[j][1], "pct": states[j][2]}
            j += 1
        out.append(dict(cur) if cur else None)
    return out


def atr_series(bars: list[dict], n: int) -> list[float | None]:
    """平均真实波幅(TR 口径): mean(max(h-l, |h-prev_c|, |l-prev_c|)) 滚动 n 日。"""
    out: list[float | None] = [None] * len(bars)
    trs: list[float] = []
    for i, b in enumerate(bars):
        pc = bars[i - 1]["close"] if i else b["close"]
        trs.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
        if i >= n:
            trs.pop(0)
        if len(trs) == n:
            out[i] = sum(trs) / n
    return out


def vol_series(vals: list[float], n: int) -> list[float | None]:
    """近 n 日收盘收益的年化波动率(样本标准差 × √243); 暖机期 None。"""
    out: list[float | None] = [None] * len(vals)
    for i in range(n, len(vals)):
        r = [vals[j] / vals[j - 1] - 1 for j in range(i - n + 1, i + 1)]
        mu = sum(r) / len(r)
        var = sum((x - mu) ** 2 for x in r) / (len(r) - 1)
        out[i] = var**0.5 * (TRADING_DAYS_PER_YEAR**0.5)
    return out


# ---------------------------------------------------------------- 指标
@dataclass
class Indicators:
    close: list[float] = field(default_factory=list)
    ma_fast: list[float | None] = field(default_factory=list)
    ma_slow: list[float | None] = field(default_factory=list)
    slope: list[float | None] = field(default_factory=list)
    below_run: list[int] = field(default_factory=list)
    pb: list[dict | None] = field(default_factory=list)
    atr: list[float | None] = field(default_factory=list)
    vol: list[float | None] = field(default_factory=list)
    first_i: int = 0


def build_indicators(bars: list[dict], inst: dict, pb_rows: list[dict]) -> Indicators:
    close = [b["close"] for b in bars]
    ind = Indicators(close=close, pb=pb_state_series([b["date"] for b in bars], pb_rows))
    n = len(close)
    if inst.get("atr_window"):
        ind.atr = atr_series(bars, int(inst["atr_window"]))
    if inst.get("weight_mode") == "vol_target":
        ind.vol = vol_series(close, int(inst.get("vol_window", 60)))
    if inst["kind"] == "valuation":
        ind.ma_fast = ma_series(close, int(inst["ma"]))
        run = 0
        for i in range(n):
            run = run + 1 if (ind.ma_fast[i] is not None and close[i] < ind.ma_fast[i]) else 0
            ind.below_run.append(run)
        ind.first_i = next((i for i in range(n) if ind.ma_fast[i] is not None and ind.pb[i]), n)
        return ind
    ind.ma_fast = ma_series(close, int(inst["fast_ma"]))
    ind.ma_slow = ma_series(close, int(inst["slow_ma"]))
    ind.slope = slope_series(ind.ma_slow, SLOPE_LOOKBACK)
    ind.first_i = next(
        (i for i in range(n) if ind.ma_fast[i] is not None and ind.ma_slow[i] is not None and ind.slope[i] is not None),
        n,
    )
    return ind


def gate_ok(inst: dict, ind: Indicators, i: int) -> bool:
    """趋势闸门: 价格在慢线上方(159949) / 慢线斜率向上(588000)。"""
    if inst["gate"] == "price_above_slow":
        ms = ind.ma_slow[i]
        return ms is not None and ind.close[i] > ms
    s = ind.slope[i]
    return s is not None and s > 0


def cross_up(vals: list[float], ma: list[float | None], i: int) -> bool:
    """收盘由下向上穿越均线(信号日 t 的判据只用 t-1/t 两根)。"""
    if i <= 0:
        return False
    a, b = ma[i], ma[i - 1]
    if a is None or b is None:
        return False
    return vals[i] > a and vals[i - 1] <= b


# ---------------------------------------------------------------- 回测
@dataclass
class Trade:
    signal_date: str
    entry_i: int
    entry_date: str
    entry_px: float
    entry_raw: float
    confirm_date: str = ""
    exit_i: int = -1
    exit_date: str = ""
    exit_px: float = 0.0
    exit_raw: float = 0.0
    reason: str = ""
    peak: float = 0.0
    trough: float = 0.0
    weight: float = 1.0
    trail_armed: bool = False


@dataclass
class Result:
    trades: list[Trade] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    in_pos: list[bool] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    first_i: int = 0
    armed_count: list[int] = field(default_factory=list)
    armed: list[bool] = field(default_factory=list)
    # 末日收盘决策、待次日开盘执行的指令(给实盘“明天该干什么”的指引用):
    pending_action: str | None = None
    pending_reason: str = ""
    pending_weight: float = 1.0


def _qfq_factor(bars: list[dict]) -> float:
    f = bars[-1].get("factor") if bars else 1.0
    return f if f and f > 0 else 1.0


def entry_weight(inst: dict, ind: Indicators, i: int) -> float:
    """入场仓位: 默认满仓; 588000 按 min(1, 目标波动÷近60日年化波动) 缩放(决策日数据, 无前视)。"""
    if inst.get("weight_mode") != "vol_target":
        return 1.0
    v = ind.vol[i] if i < len(ind.vol) else None
    if not v or v <= 0:
        return 0.0
    return min(1.0, float(inst["vol_target"]) / v)


def confirm_extra_ok(inst: dict, ind: Indicators, i: int) -> bool:
    """确认日附加闸: 159949 第3天仍>MA200 且收盘≤MA60+1.5×ATR; 588000 第10天斜率仍>0。"""
    if inst.get("gate_recheck") and not gate_ok(inst, ind, i):
        return False
    if inst.get("slope_recheck"):
        s = ind.slope[i] if i < len(ind.slope) else None
        if s is None or s <= 0:
            return False
    mult = inst.get("atr_mult")
    if mult:
        mf = ind.ma_fast[i]
        atr = ind.atr[i] if i < len(ind.atr) else None
        if mf is None or atr is None:
            return False
        if ind.close[i] > mf + float(mult) * atr:
            return False
    return True


def run_backtest(bars: list[dict], inst: dict, ind: Indicators, cost: float) -> Result:
    """逐日状态机: 开盘执行前一日收盘的决定 → 收盘评估信号 → 记录净值。"""
    n = len(bars)
    res = Result(dates=[b["date"] for b in bars], first_i=ind.first_i, armed_count=[0] * n, armed=[False] * n)
    if n < 12 or ind.first_i >= n - 2:
        res.equity = [1.0] * n
        res.in_pos = [False] * n
        return res

    is_val = inst["kind"] == "valuation"
    confirm = int(inst.get("confirm_days") or 0)
    trail_arm = inst.get("trail_arm")
    trail_draw = inst.get("trail_draw")
    tp = inst.get("take_profit")
    close = ind.close
    k = 1.0 / _qfq_factor(bars)  # TR → 等比前复权(展示/成交口径, 与 TR 只差常数)
    cash, shares = 1.0, 0.0
    cur: Trade | None = None
    pending: str | None = None
    pending_w = 1.0
    reason = ""
    armed, cnt, arm_date = False, 0, ""
    last_signal = ""
    last_confirm = ""
    snap = 0
    eq = [0.0] * n
    in_pos = [False] * n

    def sell_reason(i: int, tr: Trade) -> str | None:
        """按需求文本顺序判卖出; 浮盈保护会顺便更新 tr.trail_armed 状态。"""
        cq = close[i] * k
        mf_i = ind.ma_fast[i]
        if is_val:
            st = ind.pb[i]
            if st is not None and st["pct"] >= inst["sell_pct"]:
                return f"PB分位{st['pct'] * 100:.0f}%≥{inst['sell_pct'] * 100:.0f}%"
            if ind.below_run[i] >= int(inst["break_confirm"]):
                return f"破MA{inst['ma']}×{inst['break_confirm']}日"
        elif mf_i is not None and close[i] < mf_i:
            return f"跌破MA{inst['fast_ma']}"
        if trail_arm and trail_draw:
            if not tr.trail_armed and cq / tr.entry_px - 1 >= trail_arm:
                tr.trail_armed = True
            if tr.trail_armed and cq <= tr.peak * (1 - trail_draw):
                return f"浮盈保护(≥{trail_arm * 100:.0f}%激活后自高点回撤{trail_draw * 100:.0f}%)"
        if tp and cq >= tr.entry_px * (1 + tp):
            return f"止盈×{1 + tp:.1f}"
        return None

    for i in range(n):
        b = bars[i]
        if i < ind.first_i:
            eq[i] = 1.0
            continue
        # --- A. 执行昨日收盘的委托(信息集 ≤ i-1) ---
        if pending == "buy" and cur is None:
            px = b["open"] * k * (1 + cost)
            invest = cash * pending_w
            shares = invest / px
            cash -= invest
            cur = Trade(
                signal_date=last_signal,
                entry_i=i,
                entry_date=b["date"],
                entry_px=px,
                entry_raw=b["raw_open"],
                confirm_date=last_confirm,
                peak=px,
                trough=px,
                weight=pending_w,
            )
        elif pending == "sell" and cur is not None:
            px = b["open"] * k * (1 - cost)
            cash += shares * px
            shares = 0.0
            cur.exit_i, cur.exit_date, cur.exit_px = i, b["date"], px
            cur.exit_raw = b["raw_open"]
            cur.reason = reason
            res.trades.append(cur)
            cur = None
        pending, reason = None, ""

        if cur is not None:
            cur.peak = max(cur.peak, close[i] * k)
            cur.trough = min(cur.trough, close[i] * k)

        # --- B. 收盘后评估(只用 ≤i 的数据) ---
        if cur is None:
            signal = False
            if is_val:
                st = ind.pb[i]
                signal = bool(st is not None and st["pct"] <= inst["buy_pct"] and cross_up(close, ind.ma_fast, i))
            else:
                signal = cross_up(close, ind.ma_fast, i) and gate_ok(inst, ind, i)
            if confirm == 0:
                if signal:
                    w = entry_weight(inst, ind, i)
                    if w > 0:
                        pending, pending_w = "buy", w
                        last_signal = last_confirm = b["date"]
            else:
                if not armed and signal:
                    armed, cnt, arm_date = True, 1, b["date"]
                elif armed:
                    cnt = cnt + 1 if close[i] > (ind.ma_fast[i] or 0) else 0
                    if cnt == 0:
                        armed = False
                snap = cnt
                if armed and cnt >= confirm:
                    if confirm_extra_ok(inst, ind, i):
                        w = entry_weight(inst, ind, i)
                        armed, cnt = False, 0
                        if w > 0:
                            pending, pending_w = "buy", w
                            last_signal, last_confirm = arm_date, b["date"]
                    else:  # 确认日附加闸不过 → 重置, 等下一次上穿
                        armed, cnt = False, 0
        elif i > cur.entry_i:  # T+1: 买入当日不可卖
            r = sell_reason(i, cur)
            if r:
                pending, reason = "sell", r
        res.armed_count[i] = snap
        res.armed[i] = armed
        in_pos[i] = cur is not None
        eq[i] = cash + shares * close[i] * k

    # 末日收盘决策 → 次日开盘待执行指令(实盘指引; 与期末强平无关)
    res.pending_action = pending
    res.pending_reason = reason
    res.pending_weight = pending_w

    if cur is not None:  # 期末持仓按最新收盘强平(原因标注), 保证指标可比较
        px = close[-1] * k * (1 - cost)
        cash += shares * px
        shares = 0.0
        cur.exit_i, cur.exit_date, cur.exit_px = n - 1, bars[-1]["date"], px
        cur.exit_raw = bars[-1]["raw_close"]
        cur.reason = "数据末端强平"
        res.trades.append(cur)
        eq[-1], in_pos[-1] = cash, False
    res.equity, res.in_pos = eq, in_pos
    return res
