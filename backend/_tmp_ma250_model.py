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
    ma_window: int = 250  # 买入信号均线窗口
    exit_rule: str = "ma_cross_up"  # never|ma_cross_up|ma_cross_down|dev|time|stop|target|trail|chandelier|combo
    exit_ma: int = 250  # ma_cross_up / dev / slope 用的出场均线
    target: float | None = None  # 固定止盈(0.10 = +10%)
    stop: float | None = None  # 固定止损(0.08 = -8%)
    trail: float | None = None  # 移动止损: 自持仓期最高**收盘**回撤比例
    chandelier: float | None = None  # 吊灯止损: 自持仓期最高**价**回撤比例
    max_hold: int | None = None  # 时间止损(交易日)
    hard_stop: float | None = None  # 硬止损(风控叠加层, 对**所有**出场规则生效)
    dev_k: float | None = None  # 偏离度出场: close >= MA_exit*(1+k)
    slope_exit: bool = False  # 叠加: 出场均线拐头向下即卖
    entry_timing: str = "next_open"  # same_close | next_open | next_close
    exit_timing: str = "next_open"  # same_close | next_open | next_close | intraday
    cost: float = 0.0003  # 单边成本
    cash_rate: float = 0.0  # 空仓现金年化
    signal_on: str = "tr"  # tr | raw
    signal_from: str | None = None  # 用另一标的的收盘出信号(如价格指数), 盈亏仍用本标 TR
    entry_buffer: float = 0.0  # 需跌破 MA*(1-buffer) 才触发买入
    mirror: bool = False  # True = 镜像策略(上穿买/跌破卖)对照
    gate_map: dict[str, float] | None = None  # 日期 → 门控值(如 PE 的 as-of 分位数), 仅影响入场
    gate_max: float | None = None  # 门控值 ≤ 此值才允许入场(None = 不启用)
    core_weight: float = 0.0  # 核心底仓比例: 首日开盘买入并永久持有, 仅剩余资金做战术
    reentry_cooldown: int = 0  # 平仓后至少隔 N 根 bar 才允许再入场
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
        m: dict = {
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
        if last is None:
            return None
        out.append(last)
    return out
