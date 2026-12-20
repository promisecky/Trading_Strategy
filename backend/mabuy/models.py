from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as _date

EXIT_RULES = ("target", "ma_cross_up", "trail", "time", "never")
TIMINGS = ("next_open", "same_close", "next_close", "intraday")


@dataclass
class Params:
    ma: int = 250
    exit_rule: str = "target"
    target_pct: float = 10.0  # 止盈百分比(正数, 如 10 表示 +10%)
    hard_stop_pct: float | None = None  # 硬止损百分比(风控叠加层, 对所有出场规则生效)
    trail_pct: float | None = None  # 移动止损: 自持仓期最高收盘回撤百分比
    max_hold: int | None = None  # 时间止损(交易日)
    exit_ma: int = 250  # ma_cross_up 用的出场均线
    cost: float = 0.0003  # 单边成本
    cash_rate: float = 0.0  # 空仓现金年化
    signal: str = "tr"  # tr(全收益/前复权) | raw(不复权看图)
    entry_buffer_pct: float = 0.0  # 需跌破 MA×(1-buffer) 才触发
    entry_timing: str = "next_open"
    exit_timing: str = "next_open"
    start: str | None = None
    end: str | None = None

    def validate(self) -> None:
        if self.exit_rule not in EXIT_RULES:
            raise ValueError(f"exit_rule 必须是 {EXIT_RULES} 之一, 收到 {self.exit_rule!r}")
        if self.entry_timing not in TIMINGS or self.exit_timing not in TIMINGS:
            raise ValueError(f"成交时点必须是 {TIMINGS} 之一")
        if self.signal not in ("tr", "raw"):
            raise ValueError("signal 必须是 tr 或 raw")
        if self.ma < 5:
            raise ValueError("均线窗口至少 5 日")
        if self.target_pct is not None and self.target_pct <= 0:
            raise ValueError("止盈必须为正百分比")


def _cal_days(d0: str, d1: str) -> int:
    return (_date.fromisoformat(d1) - _date.fromisoformat(d0)).days


def ma_series(closes: list[float], n: int) -> list[float | None]:
    """滚动均线: ma[t] = mean(closes[t-n+1..t]); 不足 n 根为 None(暖机期不出信号)。"""
    out: list[float | None] = [None] * len(closes)
    if n <= 0 or len(closes) < n:
        return out
    s = sum(closes[:n])
    out[n - 1] = s / n
    for i in range(n, len(closes)):
        s += closes[i] - closes[i - n]
        out[i] = s / n
    return out


def to_qfq(bars: list[dict]) -> list[dict]:
    """TR → 等比前复权(锚定末日因子), 使展示价与今日市场价可比。

    qfq = TR / factor_last; 因 factor_last 为常数, 日收益率与 MA 交叉信号不变。
    指数(factor 恒为 1)原样返回。
    """
    if not bars:
        return []
    f_last = bars[-1].get("factor") or 1.0
    if abs(f_last - 1.0) < 1e-12:
        return [dict(b) for b in bars]
    out = []
    for b in bars:
        c = dict(b)
        for k in ("open", "high", "low", "close"):
            if c.get(k) is not None:
                c[k] = c[k] / f_last
        c["factor"] = (b.get("factor") or 1.0) / f_last
        out.append(c)
    return out


@dataclass
class _Trade:
    entry_i: int
    entry_date: str
    entry_px: float
    entry_raw: float
    signal_date: str
    exit_i: int = -1
    exit_date: str = ""
    exit_px: float = 0.0
    exit_raw: float = 0.0
    reason: str = ""
    peak_close: float = 0.0
    trough_close: float = 0.0


@dataclass
class _Result:
    p: Params
    trades: list[_Trade] = field(default_factory=list)
    equity: list[float] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    in_pos: list[bool] = field(default_factory=list)
    bars: list[dict] = field(default_factory=list)
    ma: list[float | None] = field(default_factory=list)
    first_i: int = -1
    bh_curve: list[float] = field(default_factory=list)
