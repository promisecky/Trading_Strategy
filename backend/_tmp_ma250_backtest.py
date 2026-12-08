"""实验专用(非生产): MA250 跌破策略回测引擎。

第一性原理与防前视约定:
  1. 信号在 bar t 收盘后计算, 只允许使用 ≤t 的数据(均线/峰值/持仓天数);
  2. 成交时点默认 t+1 开盘(实盘可执行), 另提供 t 收盘(乐观上界)与 t+1 收盘(保守);
     止损/止盈/移动止损另提供 intraday 模式(真实挂单: 跳空穿越则按开盘价成交,
     同日多空双向都触及时按**不利的一侧**成交 — 保守约定);
  3. A 股 ETF T+1: 买入当日不可卖, 故出场条件只在 i > entry_bar 的 bar 上评估;
  4. 空仓期现金按 cash_rate 计息(默认 0, 变体 1.5%/年);
  5. 成本按单边比例 cost 计(佣金+滑点), 默认 0.03%;
  6. 序列用自建全收益(TR)口径: 分红按除息日前收盘再投资, 与中证全收益指数一致;
     可选 signal_on="raw" 用原始价定信号(检验"看图口径"差异);
  7. 期末未平仓按最后收盘价强制平掉(原因标 END_OF_DATA), 便于统一口径统计。

内置自检(self_test): 截断数据不改变历史成交(无未来函数)、均线定义复核、
T+1 不被违反、零成本+永不卖出 == 买入持有、时间止损持仓天数正确。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date as _date
from pathlib import Path

DIR = Path("/tmp/ma250")
TRADING_DAYS = 243
RF = 0.015  # 无风险利率(夏普用)

LEVEL_RULES = ("stop", "target", "trail", "chandelier", "combo")


@dataclass
class Cfg:
    ma_window: int = 250             # 买入信号均线窗口
    exit_rule: str = "ma_cross_up"   # never|ma_cross_up|ma_cross_down|dev|time|stop|target|trail|chandelier|combo
    exit_ma: int = 250               # ma_cross_up / dev / slope 用的出场均线
    target: float | None = None      # 固定止盈(0.10 = +10%)
    stop: float | None = None        # 固定止损(0.08 = -8%)
    trail: float | None = None       # 移动止损: 自持仓期最高**收盘**回撤比例
    chandelier: float | None = None  # 吊灯止损: 自持仓期最高**价**回撤比例
    max_hold: int | None = None      # 时间止损(交易日)
    hard_stop: float | None = None   # 硬止损(风控叠加层, 对**所有**出场规则生效)
    dev_k: float | None = None       # 偏离度出场: close >= MA_exit*(1+k)
    slope_exit: bool = False         # 叠加: 出场均线拐头向下即卖
    entry_timing: str = "next_open"  # same_close | next_open | next_close
    exit_timing: str = "next_open"   # same_close | next_open | next_close | intraday
    cost: float = 0.0003             # 单边成本
    cash_rate: float = 0.0           # 空仓现金年化
    signal_on: str = "tr"            # tr | raw
    signal_from: str | None = None   # 用另一标的的收盘出信号(如价格指数), 盈亏仍用本标 TR
    entry_buffer: float = 0.0        # 需跌破 MA*(1-buffer) 才触发买入
    mirror: bool = False             # True = 镜像策略(上穿买/跌破卖)对照
    gate_map: dict[str, float] | None = None  # 日期 → 门控值(如 PE 的 as-of 分位数), 仅影响入场
    gate_max: float | None = None    # 门控值 ≤ 此值才允许入场(None = 不启用)
    core_weight: float = 0.0         # 核心底仓比例: 首日开盘买入并永久持有, 仅剩余资金做战术
    reentry_cooldown: int = 0        # 平仓后至少隔 N 根 bar 才允许再入场
    start: str | None = None
    end: str | None = None


@dataclass
class Trade:
    entry_i: int
    entry_date: str
    entry_px: float
    entry_raw: float
    exit_i: int = -1
    exit_date: str = ""
    exit_px: float = 0.0
    exit_raw: float = 0.0
    reason: str = ""
    peak_close: float = 0.0
    peak_high: float = 0.0
    trough_close: float = 0.0

    @property
    def gross(self) -> float:
        return self.exit_px / self.entry_px - 1 if self.exit_px else 0.0

    @property
    def days(self) -> int:
        return self.exit_i - self.entry_i


@dataclass
class Result:
    cfg: Cfg
    tag: str
    trades: list[Trade] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    in_pos: list[bool] = field(default_factory=list)
    first_signal_i: int = -1
    n: int = 0
    bh_curve: list[float] = field(default_factory=list)
    bh_dates: list[str] = field(default_factory=list)
    bars: list[dict] = field(default_factory=list)

    def _years(self) -> float:
        return max(_cal_days(self.dates[0], self.dates[-1]) / 365.25, 1e-9) if len(self.dates) > 1 else 1e-9

    def _cagr(self, curve: list[float], dates: list[str]) -> float:
        if len(curve) < 2 or curve[0] <= 0:
            return 0.0
        yrs = max(_cal_days(dates[0], dates[-1]) / 365.25, 1e-9)
        return (curve[-1] / curve[0]) ** (1 / yrs) - 1

    def _mdd(self, curve: list[float]) -> float:
        peak, mdd = curve[0], 0.0
        for v in curve:
            peak = max(peak, v)
            mdd = min(mdd, v / peak - 1)
        return mdd

    def _rets(self, curve: list[float]) -> list[float]:
        return [curve[i] / curve[i - 1] - 1 for i in range(1, len(curve))]

    def _sharpe(self, curve: list[float]) -> float:
        r = self._rets(curve)
        if len(r) < 3:
            return 0.0
        mu = sum(r) / len(r)
        sd = (sum((x - mu) ** 2 for x in r) / (len(r) - 1)) ** 0.5
        return (mu - RF / TRADING_DAYS) / sd * (TRADING_DAYS**0.5) if sd else 0.0

    def _sortino(self, curve: list[float]) -> float:
        r = self._rets(curve)
        if len(r) < 3:
            return 0.0
        mu = sum(r) / len(r)
        dn = [x for x in r if x < 0]
        if not dn:
            return 0.0
        dsd = (sum(x * x for x in dn) / len(r)) ** 0.5
        return (mu - RF / TRADING_DAYS) / dsd * (TRADING_DAYS**0.5) if dsd else 0.0

    def _vol(self, curve: list[float]) -> float:
        r = self._rets(curve)
        if len(r) < 3:
            return 0.0
        mu = sum(r) / len(r)
        return (sum((x - mu) ** 2 for x in r) / (len(r) - 1)) ** 0.5 * (TRADING_DAYS**0.5)

    def metrics(self) -> dict:
        eq = self.equity
        if len(eq) < 2:
            return {}
        closed = [t for t in self.trades if t.exit_i >= 0]
        wins = [t for t in closed if t.gross > 0]
        losses = [t for t in closed if t.gross <= 0]
        gw = sum(t.gross for t in wins)
        gl = -sum(t.gross for t in losses)
        yrs = self._years()
        mdd = self._mdd(eq)
        cagr = self._cagr(eq, self.dates)
        m = {
            "window": f"{self.dates[0]}~{self.dates[-1]}",
            "years": yrs,
            "days": len(eq),
            "total_ret": eq[-1] / eq[0] - 1,
            "cagr": cagr,
            "mdd": mdd,
            "calmar": cagr / abs(mdd) if mdd < 0 else 0.0,
            "vol": self._vol(eq),
            "sharpe": self._sharpe(eq),
            "sortino": self._sortino(eq),
            "exposure": sum(1 for x in self.in_pos if x) / len(self.in_pos),
            "n_trades": len(closed),
            "win_rate": len(wins) / len(closed) if closed else 0.0,
            "avg_win": gw / len(wins) if wins else 0.0,
            "avg_loss": -gl / len(losses) if losses else 0.0,
            "profit_factor": gw / gl if gl > 0 else (float("inf") if gw > 0 else 0.0),
            "expectancy": (gw - gl) / len(closed) if closed else 0.0,
            "avg_hold_days": sum(t.days for t in closed) / len(closed) if closed else 0.0,
            "max_hold_days": max((t.days for t in closed), default=0),
            "max_lock_years": max((_cal_days(t.entry_date, t.exit_date) / 365.25 for t in closed), default=0.0),
            "worst_trough": min((t.trough_close / t.entry_px - 1 for t in closed), default=0.0),
            "trades_per_year": len(closed) / yrs,
            "best": max((t.gross for t in closed), default=0.0),
            "worst": min((t.gross for t in closed), default=0.0),
            "avg_peak_gain": sum(t.peak_close / t.entry_px - 1 for t in closed) / len(closed) if closed else 0.0,
            "avg_giveback": (
                sum((t.peak_close / t.entry_px - 1) - t.gross for t in closed) / len(closed) if closed else 0.0
            ),
            "bh_total_ret": self.bh_curve[-1] / self.bh_curve[0] - 1 if self.bh_curve else 0.0,
            "bh_cagr": self._cagr(self.bh_curve, self.bh_dates) if self.bh_curve else 0.0,
            "bh_mdd": self._mdd(self.bh_curve) if self.bh_curve else 0.0,
            "bh_sharpe": self._sharpe(self.bh_curve) if self.bh_curve else 0.0,
        }
        m["excess_ret"] = m["total_ret"] - m["bh_total_ret"]
        m["excess_cagr"] = m["cagr"] - m["bh_cagr"]
        # 年化超额/年化波动 比(信息比率近似, 用策略与基准的日收益差)
        if self.bh_curve and len(self.bh_curve) == len(eq):
            rs, rb = self._rets(eq), self._rets(self.bh_curve)
            d = [a - b for a, b in zip(rs, rb)]
            mu = sum(d) / len(d)
            sd = (sum((x - mu) ** 2 for x in d) / max(len(d) - 1, 1)) ** 0.5
            m["info_ratio"] = mu / sd * (TRADING_DAYS**0.5) if sd else 0.0
        else:
            m["info_ratio"] = 0.0
        return m


def load_canon() -> dict:
    return json.loads((DIR / "canonical.json").read_text())


def _cal_days(d0: str, d1: str) -> int:
    return (_date.fromisoformat(d1) - _date.fromisoformat(d0)).days


def ma_series(closes: list[float], n: int) -> list[float | None]:
    """滚动均线: ma[t] = mean(closes[t-n+1..t]), 不足 n 根为 None(暖机期不出信号)。"""
    out: list[float | None] = [None] * len(closes)
    if n <= 0 or len(closes) < n:
        return out
    s = sum(closes[:n])
    out[n - 1] = s / n
    for i in range(n, len(closes)):
        s += closes[i] - closes[i - n]
        out[i] = s / n
    return out


def align_signal(bars: list[dict], from_tag: str, canon: dict | None = None) -> list[float] | None:
    """将另一标的的收盘按日期对齐到 bars; 覆盖不足 95% 则返回 None(不静默降级)。"""
    src = (canon or load_canon()).get(from_tag)
    if not src:
        return None
    m = {b["date"]: b["close"] for b in src["bars"]}
    vals = [m.get(b["date"]) for b in bars]
    if sum(1 for v in vals if v is None) > len(vals) * 0.05:
        return None
    last = None
    out = []
    for v in vals:  # 缺失日用前值填充(仅影响信号, 不影响盈亏)
        last = v if v is not None else last
        out.append(last)
    return out if all(x is not None for x in out) else None


def run(tag: str, bars_all: list[dict], cfg: Cfg) -> Result:
    bars = bars_all
    if cfg.start:
        bars = [b for b in bars if b["date"] >= cfg.start]
    if cfg.end:
        bars = [b for b in bars if b["date"] <= cfg.end]
    n = len(bars)
    res = Result(cfg=cfg, tag=tag, n=n, bars=bars)
    N = cfg.ma_window
    if n < N + 5:
        return res

    def sig(i: int, key: str = "close") -> float:
        """信号口径价格: tr(默认, 全收益) 或 raw(原始价, 即"看图不复权"口径)。"""
        return bars[i]["raw_close"] if cfg.signal_on == "raw" else bars[i][key]

    sclose = [sig(i) for i in range(n)]
    if cfg.signal_from:
        ext = align_signal(bars, cfg.signal_from)
        if ext is None:
            raise ValueError(f"signal_from={cfg.signal_from} 无法对齐到 {tag} 的交易日")
        sclose = ext
    ma = ma_series(sclose, N)
    need_ex = cfg.exit_rule in ("ma_cross_up", "ma_cross_down", "dev") or cfg.slope_exit
    ma_ex = ma_series(sclose, cfg.exit_ma) if need_ex else ma
    below = [ma[i] is not None and sclose[i] < ma[i] * (1 - cfg.entry_buffer) for i in range(n)]
    below_x = [ma_ex[i] is not None and sclose[i] < ma_ex[i] for i in range(n)]

    first = N
    if need_ex:
        first = max(first, cfg.exit_ma)
    while first < n and (ma[first] is None or (need_ex and ma_ex[first] is None)):
        first += 1
    res.first_signal_i = first
    if first >= n - 1:
        return res

    cash_daily = (1 + cfg.cash_rate) ** (1 / TRADING_DAYS) - 1
    cash, shares = 1.0 - cfg.core_weight, 0.0
    # 核心底仓: 在首个可交易日开盘买入, 全程不动(含买入成本)
    core_shares = cfg.core_weight / (bars[first]["open"] * (1 + cfg.cost)) if cfg.core_weight > 0 else 0.0
    pending: str | None = None
    pending_reason = ""
    levels: dict[str, float] = {}
    cur: Trade | None = None
    last_exit_i = -10**9

    def entry_cond(i: int) -> bool:
        if i <= first or ma[i] is None or ma[i - 1] is None:
            return False
        if cfg.gate_map is not None and cfg.gate_max is not None:
            g = cfg.gate_map.get(bars[i]["date"])
            if g is None or g > cfg.gate_max:
                return False
        if cfg.mirror:
            p = ma_ex[i] is not None and ma_ex[i - 1] is not None
            return bool(p and (not below_x[i]) and below_x[i - 1])
        return bool(below[i] and not below[i - 1])

    def exit_close_reason(i: int, tr: Trade) -> str | None:
        """收盘信号型出场(仅用 ≤i 数据)。"""
        c = sclose[i]
        rule = cfg.exit_rule
        # 硬止损风控层: 先于任何规则判定
        if cfg.hard_stop and c <= tr.entry_px * (1 - cfg.hard_stop):
            return f"hard_stop{-cfg.hard_stop * 100:.0f}%"
        if rule == "never":
            return None
        if rule == "time":
            return f"time>{cfg.max_hold}d" if cfg.max_hold and i - tr.entry_i >= cfg.max_hold else None
        if rule == "ma_cross_down":
            # 镜像策略专用: 跌破出场均线即清仓(经典年线趋势择时)
            if i > 0 and (not below_x[i - 1]) and below_x[i]:
                return f"cross_down_MA{cfg.exit_ma}"
            return None
        if rule == "ma_cross_up":
            if i > 0 and below_x[i - 1] and not below_x[i]:
                return f"cross_up_MA{cfg.exit_ma}"
            if cfg.slope_exit and ma_ex[i] is not None and ma_ex[i - 1] is not None and ma_ex[i] < ma_ex[i - 1]:
                return f"MA{cfg.exit_ma}拐头"
            return None
        if rule == "dev":
            if ma_ex[i] is not None and cfg.dev_k is not None and c >= ma_ex[i] * (1 + cfg.dev_k):
                return f"偏离MA{cfg.exit_ma}≥{cfg.dev_k * 100:.0f}%"
            if cfg.slope_exit and ma_ex[i] is not None and ma_ex[i - 1] is not None and ma_ex[i] < ma_ex[i - 1]:
                return f"MA{cfg.exit_ma}拐头"
            return None
        if rule in LEVEL_RULES:
            if cfg.stop and c <= tr.entry_px * (1 - cfg.stop):
                return f"stop{-cfg.stop * 100:.0f}%"
            if cfg.trail and c <= tr.peak_close * (1 - cfg.trail):
                return f"trail{-cfg.trail * 100:.0f}%"
            if cfg.chandelier and c <= tr.peak_high * (1 - cfg.chandelier):
                return f"chand{-cfg.chandelier * 100:.0f}%"
            if cfg.target and c >= tr.entry_px * (1 + cfg.target):
                return f"target+{cfg.target * 100:.0f}%"
            if rule == "combo" and cfg.max_hold and i - tr.entry_i >= cfg.max_hold:
                return f"time>{cfg.max_hold}d"
            return None
        return None

    def exit_levels(i: int, tr: Trade) -> dict[str, float]:
        """intraday 挂单价位(用 ≤i 数据确定, 次日生效)。bear=止损侧, bull=止盈侧。

        止损侧取"最高"的触发价(最先被触及), 止盈侧取"最低"的触发价;
        同日两侧都触及时由调用方按 bear 优先(保守约定)。
        """
        lv: dict[str, float] = {}
        bear = []
        if cfg.hard_stop:
            bear.append(tr.entry_px * (1 - cfg.hard_stop))
        if cfg.stop:
            bear.append(tr.entry_px * (1 - cfg.stop))
        if cfg.trail:
            bear.append(tr.peak_close * (1 - cfg.trail))
        if cfg.chandelier:
            bear.append(tr.peak_high * (1 - cfg.chandelier))
        if bear:
            lv["bear"] = max(bear)
        bull = []
        if cfg.target:
            bull.append(tr.entry_px * (1 + cfg.target))
        if cfg.dev_k is not None and cfg.exit_rule == "dev" and ma_ex[i] is not None:
            bull.append(ma_ex[i] * (1 + cfg.dev_k))
        if bull:
            lv["bull"] = min(bull)
        return lv

    def do_buy(i: int, price: float) -> None:
        nonlocal cash, shares, cur
        shares = cash / (price * (1 + cfg.cost))
        cash = 0.0
        cur = Trade(
            entry_i=i, entry_date=bars[i]["date"], entry_px=price, entry_raw=bars[i]["raw_close"],
            peak_close=price, peak_high=bars[i]["high"], trough_close=price,
        )
        res.trades.append(cur)

    def do_sell(i: int, price: float, reason: str) -> None:
        nonlocal cash, shares, cur, last_exit_i
        if cur is None:
            return
        cash = shares * price * (1 - cfg.cost)
        shares = 0.0
        cur.exit_i, cur.exit_date, cur.exit_px, cur.exit_raw = i, bars[i]["date"], price, bars[i]["raw_close"]
        cur.reason = reason
        last_exit_i = i
        cur = None

    def exec_price(i: int, timing: str) -> float:
        # intraday 仅适用于价位单; 若收盘信号单落到这里, 按次日开盘成交(保守)
        t = "next_open" if timing == "intraday" else timing
        return {"next_open": bars[i]["open"], "next_close": bars[i]["close"], "same_close": bars[i]["close"]}[t]

    for i in range(first, n):
        b = bars[i]
        # --- A. 执行前一日收盘后决定的挂单(全部为 ≤i-1 信息) ---
        if pending == "buy" and cur is None:
            do_buy(i, exec_price(i, cfg.entry_timing))
        elif pending == "sell" and cur is not None:
            do_sell(i, exec_price(i, cfg.exit_timing), pending_reason)
        elif levels and cur is not None:
            bear, bull = levels.get("bear"), levels.get("bull")
            hit, why = None, ""
            if bear is not None and (b["open"] <= bear or b["low"] <= bear):
                hit, why = (b["open"] if b["open"] <= bear else bear), "bear_gap" if b["open"] <= bear else "bear"
            elif bull is not None and (b["open"] >= bull or b["high"] >= bull):
                hit, why = (b["open"] if b["open"] >= bull else bull), "bull_gap" if b["open"] >= bull else "bull"
            if hit is not None:
                do_sell(i, hit, f"{why}@{hit:.4f}")
        pending, pending_reason, levels = None, "", {}

        if cur is not None:
            cur.peak_close = max(cur.peak_close, b["close"])
            cur.peak_high = max(cur.peak_high, b["high"])
            cur.trough_close = min(cur.trough_close, b["close"])

        # --- B. 收盘后评估信号(仅用 ≤i 数据) ---
        if cur is None:
            if i - last_exit_i > cfg.reentry_cooldown and entry_cond(i):
                if cfg.entry_timing == "same_close":
                    do_buy(i, b["close"])
                else:
                    pending = "buy"
        elif i > cur.entry_i:  # T+1
            use_intraday = cfg.exit_timing == "intraday" and (cfg.exit_rule in LEVEL_RULES or bool(cfg.hard_stop))
            if use_intraday:
                levels = exit_levels(i, cur)
            else:
                reason = exit_close_reason(i, cur)
                if reason:
                    if cfg.exit_timing == "same_close":
                        do_sell(i, b["close"], reason)
                    else:
                        pending, pending_reason = "sell", reason

        # --- C. 逐日净值(现金按日计息; 含核心底仓) ---
        res.equity.append(cash + (shares + core_shares) * b["close"])
        res.dates.append(b["date"])
        res.in_pos.append(shares > 0)
        cash *= 1 + cash_daily

    if cur is not None and shares > 0:
        do_sell(n - 1, bars[n - 1]["close"], "END_OF_DATA")
        res.equity[-1] = cash + core_shares * bars[n - 1]["close"]
        res.in_pos[-1] = False

    # 基准: 同窗口买入持有(first 日开盘买入, 含单边买入成本, 期末按收盘估值)
    p0 = bars[first]["open"] * (1 + cfg.cost)
    res.bh_curve = [b["close"] / p0 for b in bars[first:]]
    res.bh_dates = [b["date"] for b in bars[first:]]
    return res


def self_test() -> list[str]:
    errs: list[str] = []
    bars = load_canon()["H00151"]["bars"]
    closes = [b["close"] for b in bars]

    # 1) 均线定义与暖机期
    ma = ma_series(closes, 250)
    for i in (249, 500, 1000, len(closes) - 1):
        ref = sum(closes[i - 249 : i + 1]) / 250
        if ma[i] is None or abs(ma[i] - ref) > 1e-9:
            errs.append(f"均线定义不符 i={i}")
    if any(x is not None for x in ma[:249]):
        errs.append("暖机期出现非 None 均线(前视风险)")

    cfg = Cfg(exit_rule="ma_cross_up", cost=0.0)
    full = run("H00151", bars, cfg)
    if not full.trades:
        errs.append("基线配置未产生任何交易")

    # 2) 无未来函数: 截断数据后历史成交必须完全一致
    for k in (1200, 2600, len(bars) - 50):
        part = run("H00151", bars[:k], cfg)
        ft = [(t.entry_date, t.exit_date, round(t.gross, 10)) for t in full.trades
              if t.entry_i < k and 0 <= t.exit_i < k - 1]
        pt = [(t.entry_date, t.exit_date, round(t.gross, 10)) for t in part.trades
              if t.exit_i >= 0 and t.reason != "END_OF_DATA" and t.exit_i < k - 1]
        if ft != pt:
            errs.append(f"截断 k={k}: 历史成交不一致 全量{len(ft)}笔 vs 截断{len(pt)}笔")

    # 3) T+1
    for t in full.trades:
        if t.exit_i >= 0 and t.exit_i <= t.entry_i:
            errs.append(f"违反 T+1: {t.entry_date} 买 / {t.exit_date} 卖")

    # 4) 零成本 + 永不卖出 ⇒ 等价于首笔入场后买入持有(收盘口径)
    r2 = run("H00151", bars, Cfg(exit_rule="never", cost=0.0))
    if r2.trades:
        t0 = r2.trades[0]
        j = t0.entry_i - r2.first_signal_i
        got = r2.equity[-1] / r2.equity[j] - 1
        ref = bars[-1]["close"] / bars[t0.entry_i]["close"] - 1
        if abs(got - ref) > 1e-9:
            errs.append(f"零成本恒等式不符: 引擎 {got:.9f} vs 手算 {ref:.9f}")

    # 5) 时间止损持仓天数
    r3 = run("H00151", bars, Cfg(exit_rule="time", max_hold=5, cost=0.0))
    for t in r3.trades:
        if t.reason.startswith("time") and t.exit_i - t.entry_i != 6:
            errs.append(f"time>5d 持仓 {t.exit_i - t.entry_i} 根(应为 6: 信号在第5根收盘, 次日开盘成交)")

    # 6) intraday 成交价必须在当日 [low, high] 区间内(不能凭空成交)
    r4 = run("H00151", bars, Cfg(exit_rule="trail", trail=0.05, exit_timing="intraday", cost=0.0))
    for t in r4.trades:
        if t.exit_i >= 0 and t.reason != "END_OF_DATA":
            bb = bars[t.exit_i]
            if not (bb["low"] * 0.9999 <= t.exit_px <= bb["high"] * 1.0001):
                errs.append(f"intraday 成交价越界 {t.exit_date}: {t.exit_px} ∉ [{bb['low']}, {bb['high']}]")

    # 7) 成本单调性: 成本越高, 终值越低
    prev = None
    for c in (0.0, 0.0003, 0.001, 0.003):
        v = run("H00151", bars, Cfg(exit_rule="ma_cross_up", cost=c)).equity[-1]
        if prev is not None and v > prev + 1e-12:
            errs.append(f"成本 {c} 终值 {v:.6f} 反而高于更低成本 {prev:.6f}")
        prev = v

    # 8) 暴露率口径: 首笔入场后“永不卖”应全程持仓; 时间止损应显著低于 100%
    r8 = run("H00151", bars, Cfg(exit_rule="never", cost=0.0))
    m8 = r8.metrics()
    j0 = r8.trades[0].entry_i - r8.first_signal_i if r8.trades else 0
    if not all(r8.in_pos[j0:-1]) or m8["exposure"] > 1.0:
        errs.append(f"永不卖入场后应全程持仓, 实际暴露 {m8['exposure']:.3f}")
    e_time = run("H00151", bars, Cfg(exit_rule="time", max_hold=20, cost=0.0)).metrics()["exposure"]
    if not (0 < e_time < 0.9):
        errs.append(f"time>20d 的暴露率应远低于100%, 实际 {e_time:.3f}")

    # 9) 硬止损生效: 启用后单笔最大亏损不应超过阈值+跳空容忍
    hs = 0.10
    r9 = run("H00151", bars, Cfg(exit_rule="never", hard_stop=hs, cost=0.0))
    worst = min((t.gross for t in r9.trades if t.reason.startswith("hard_stop")), default=0.0)
    if worst < -(hs + 0.12):
        errs.append(f"硬止损{hs:.0%} 却出现单笔 {worst:.1%} 的亏损(超出跳空容忍)")

    # 10) 核心底仓=100% 且永不卖 ⇒ 必须与买入持有完全相等(账务自校验)
    r10 = run("H00151", bars, Cfg(exit_rule="never", core_weight=1.0, cost=0.0003))
    if abs(r10.equity[-1] - r10.bh_curve[-1]) > 1e-9:
        errs.append(f"core_weight=1 终值 {r10.equity[-1]:.9f} != 买入持有 {r10.bh_curve[-1]:.9f}")

    # 11) 全进全出账务恒等: 期末净值 == 逐笔净收益连乘积(零核心仓/零现金利息)
    for cc in (0.0, 0.0003):
        r11 = run("H00151", bars, Cfg(exit_rule="ma_cross_up", exit_ma=250, cost=cc))
        prod = 1.0
        for t in r11.trades:
            prod *= t.exit_px * (1 - cc) / (t.entry_px * (1 + cc))
        if abs(prod - r11.equity[-1]) > 1e-9:
            errs.append(f"账务恒等式不符(cost={cc}): 连乘 {prod:.9f} vs 期末净值 {r11.equity[-1]:.9f}")
    return errs


if __name__ == "__main__":
    errs = self_test()
    print("引擎自检:", "全部通过 ✓" if not errs else f"{len(errs)} 项失败")
    for e in errs[:20]:
        print("  ✗", e)
