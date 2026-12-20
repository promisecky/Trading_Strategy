from __future__ import annotations

from tests.test_value_backtest import (
    BUY_COST,
    DATES,
    SELL_COST_OLD,
    N,
    biz_dates,
    dip_closes,
    kline_from,
    pe_const,
    snap,
)
from value.backtest import run_backtest


def test_stamp_tax_halved_after_2023():
    """同一笔往返, 执行日在 2023-08-28 后印花税减半 → 实现盈亏更高, 差值≈5bp。"""

    def one_round(dates: list[str]) -> float:
        closes = dip_closes()
        closes[150] = 1.05
        closes[151] = 1.00
        kl = {"A": kline_from(closes, opens={121: 0.90}, dates=dates)}
        res = run_backtest(dates, kl, {"A": snap("A")}, pe_const(["A"], dates=dates), idle_yield_pct=0.0)
        return next(t["pnl_pct"] for t in res["trade_log"] if t["action"] == "SELL")

    pnl_2018 = one_round(DATES)  # 执行日 2018-08 → 10bp
    dates_2023 = biz_dates("2023-06-01", N)  # 执行日 2023-12 → 5bp
    pnl_2023 = one_round(dates_2023)
    diff = pnl_2023 - pnl_2018
    assert 0.03 < diff < 0.09, f"印花税减半应带来约 5bp 改善, 实际 {diff:.4f}pp"
    expect_2018 = ((1.00 / 0.90) * (1 - BUY_COST) * (1 - SELL_COST_OLD) - 1) * 100
    assert abs(pnl_2018 - expect_2018) < 0.006  # 实现盈亏精确到费率(pnl 落库保留 2 位小数)


# ---------------------------------------------------------------- v3 新增: 涨跌停(D1)


def test_limit_down_one_word_defers_sell():
    """一字跌停(开=高=低=跌停价)卖不出 → 顺延至次日可成交时执行; 冷却自实际执行日起算。"""
    closes = dip_closes()
    closes[150] = 0.79  # 止损信号日
    closes[151] = 0.71  # 执行日一字跌停: round(0.79×0.9,2)=0.71
    closes[152] = 0.70
    opens = {121: 0.90, 151: 0.71, 152: 0.70}
    highs = {151: 0.71, 152: 0.72}
    lows = {151: 0.71, 152: 0.69}
    res = run_backtest(
        DATES, {"A": kline_from(closes, opens, highs, lows)}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0
    )
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    assert len(sells) == 1
    assert sells[0]["exec_date"] == DATES[152]  # 跌停日顺延, 次日开板成交
    assert any(b["action"] == "SELL" and b["date"] == DATES[151] for b in res["blocked"])
    assert res["final"]["cooldown_until"]["A"] == 152 + 40  # 冷却自实际执行日
    # 实现盈亏按实际成交价 0.70(净额, 落库 2 位小数)
    expect = ((0.70 / 0.90) * (1 - BUY_COST) * (1 - SELL_COST_OLD) - 1) * 100
    assert abs(sells[0]["pnl_pct"] - expect) < 0.006


def test_limit_down_open_but_board_trades_fills():
    """开盘触跌停但盘中开板(high > 跌停价) → 竞价单可成交, 不顺延。"""
    closes = dip_closes()
    closes[150] = 0.79
    closes[151] = 0.74
    opens = {121: 0.90, 151: 0.71}
    highs = {151: 0.75}
    lows = {151: 0.71}
    res = run_backtest(
        DATES, {"A": kline_from(closes, opens, highs, lows)}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0
    )
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    assert sells[0]["exec_date"] == DATES[151] and sells[0]["price"] == 0.71
    assert not res["blocked"]


def test_limit_up_one_word_abandons_buy():
    """一字涨停买不进 → 放弃(不追价), 资金与槽位保持原状。"""
    closes = dip_closes()
    closes[121] = 0.96  # 执行日一字涨停: round(0.87×1.1,2)=0.96
    for i in range(122, N):
        closes[i] = 0.95
    opens = {121: 0.96}
    highs = {121: 0.96}
    lows = {121: 0.96}
    res = run_backtest(
        DATES, {"A": kline_from(closes, opens, highs, lows)}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0
    )
    assert not [t for t in res["trade_log"] if t["action"] == "BUY"]
    assert any(b["action"] == "BUY" and b["date"] == DATES[121] for b in res["blocked"])
    assert not res["final"]["positions"]
    assert abs(res["history"][-1]["equity"] - 1.0) < 1e-9


def test_gem_20pct_limit_after_reform():
    """创业板 2020-08-24 后涨跌幅 20%: 开盘 -15% 可成交(主板口径则会误判跌停)。"""
    dates = biz_dates("2021-01-01", N)
    closes = dip_closes()
    closes[150] = 0.79  # 止损信号
    closes[151] = 0.67  # 开盘 -15%: 主板已跌停(0.71), 创业板 20% 跌停价=round(0.79×0.8,2)=0.63
    opens = {121: 0.90, 151: 0.67}
    highs = {151: 0.70}
    lows = {151: 0.66}
    kl = {"300001": kline_from(closes, opens, highs, lows, dates=dates)}
    res = run_backtest(dates, kl, {"300001": snap("300001")}, pe_const(["300001"], dates=dates), idle_yield_pct=0.0)
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    assert sells[0]["exec_date"] == dates[151] and sells[0]["price"] == 0.67  # -15% 未触 20% 跌停 → 成交
    assert not res["blocked"]


def test_buy_deferred_when_suspended_on_exec_day():
    """执行日停牌 → 买入委托当日失效放弃(不追复牌价)。"""
    closes = dip_closes()
    kl = kline_from(closes, opens={121: 0.90})
    del kl[DATES[121]]  # 执行日停牌
    res = run_backtest(DATES, {"A": kl}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0)
    assert not [t for t in res["trade_log"] if t["action"] == "BUY"]
    assert any(b["action"] == "BUY" and "停牌" in b["why"] for b in res["blocked"])


# ---------------------------------------------------------------- v3 新增: 停牌卖出(D4)


def test_suspension_sell_check_resumes_on_first_trading_day():
    """持仓停牌数日后复牌即暴跌: 复牌当日必须恢复卖出检查(prev_close 用停牌前最后收盘),
    旧版要求"昨日也有行情"导致检查再延一天。"""
    closes = dip_closes()
    opens = {121: 0.90}
    kl = kline_from(closes, opens)
    for i in (150, 151, 152):
        del kl[DATES[i]]  # 停牌 3 日
    closes[153] = 0.75  # 复牌日暴跌 ≤ 0.90×0.92=0.828 → ①
    kl[DATES[153]]["close"] = 0.75
    kl[DATES[153]]["aclose"] = 0.75
    res = run_backtest(DATES, {"A": kl}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0)
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    assert len(sells) == 1 and sells[0]["rule"] == 1
    assert sells[0]["date"] == DATES[153]  # 复牌当日即出信号(不再延后)
    assert sells[0]["exec_date"] == DATES[154]


# ---------------------------------------------------------------- v3 新增: 实现盈亏(D2)


def test_realized_pnl_uses_execution_open_not_signal_close():
    """信号日收盘 1.00(表观 +11.1%), 次日开盘缺口跌至 0.95 → 报告盈亏必须按实际成交 0.95 计。"""
    closes = dip_closes()
    closes[150] = 1.05
    closes[151] = 1.00
    opens = {121: 0.90, 152: 0.95}  # 执行日缺口低开
    res = run_backtest(DATES, {"A": kline_from(closes, opens)}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0)
    sell = next(t for t in res["trade_log"] if t["action"] == "SELL")
    expect = ((0.95 / 0.90) * (1 - BUY_COST) * (1 - SELL_COST_OLD) - 1) * 100
    assert abs(sell["pnl_pct"] - expect) < 0.006
    assert sell["pnl_pct"] < 6.0  # 绝非信号日表观 +11.1%
    assert sell["price"] == 0.95


# ---------------------------------------------------------------- v3 新增: 夏普口径(D3)


def test_sharpe_deducts_risk_free():
    closes = [1.0] * N
    kl = {"A": kline_from(closes)}
    s0 = run_backtest(DATES, kl, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=2.0, risk_free_pct=0.0)
    s2 = run_backtest(DATES, kl, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=2.0, risk_free_pct=2.0)
    assert s0["metrics"]["sharpe"] > s2["metrics"]["sharpe"]  # 扣无风险利率后系统性下移


# ---------------------------------------------------------------- v3 新增: 双价空间隔离(A2)


def test_fundamental_gates_use_raw_price_space():
    """市值门用 RAW 价: HFQ=3×RAW 时, RAW 市值 150 亿(拒) 不得因 HFQ 450 亿而误入池;
    股息率门用 RAW 分母: RAW 价 20 → 5%(过), 若误用 HFQ 60 → 1.67%(拒)。"""
    closes_adj = [3.0] * N
    closes_raw = [1.0] * N
    kl_bad = kline_from(closes_adj, raw_closes=closes_raw)  # RAW 市值 = 1.0×150 = 150 < 300
    kl_ok = kline_from([60.0] * N, raw_closes=[20.0] * N)  # RAW 市值 2000 ✓, dy = 1/20 = 5% ✓
    res = run_backtest(
        DATES,
        {"BAD": kl_bad, "OK": kl_ok},
        {"BAD": snap("BAD", shares=150.0), "OK": snap("OK", shares=100.0)},
        pe_const(["BAD", "OK"]),
        idle_yield_pct=0.0,
    )
    for r in res["pool_rebuilds"]:
        assert "BAD" not in r["codes"]  # 市值门按 RAW 判定 → 拒
        assert "OK" in r["codes"]  # 股息率/市值按 RAW 判定 → 过


def test_signals_and_pnl_in_adj_space_ignoring_raw_dividend_drop():
    """持仓期间除权: RAW 价跳降 0.15(真实除权, 非亏损), HFQ 连续。
    信号/止损/盈亏必须全在 HFQ 空间 — RAW 跳降不得误触发止损, 盈亏按 HFQ 计。"""
    closes = dip_closes()  # HFQ 空间
    raw = list(closes)
    for i in range(130, N):  # 130 日除权: RAW 永久下移 0.15, HFQ 连续
        raw[i] = closes[i] - 0.15
    raw[130] = closes[130] - 0.15  # 若误用 RAW: 0.80 ≤ 0.90×0.92=0.828 → 假止损
    closes[150] = 1.05
    closes[151] = 1.00
    for i in range(150, N):
        raw[i] = closes[i] - 0.15
    opens = {121: 0.90, 152: 1.00}
    raw_opens = {121: 0.90, 152: 0.85}
    kl = {"A": kline_from(closes, opens, raw_closes=raw, raw_opens=raw_opens)}
    res = run_backtest(DATES, kl, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0)
    sells = [t for t in res["trade_log"] if t["action"] == "SELL"]
    assert len(sells) == 1 and sells[0]["rule"] == 2  # 除权日无假止损, 唯一卖出=移动止盈
    assert sells[0]["date"] == DATES[151]
    expect = ((1.00 / 0.90) * (1 - BUY_COST) * (1 - SELL_COST_OLD) - 1) * 100  # HFQ 盈亏 ≈ +10.9%
    assert abs(sells[0]["pnl_pct"] - expect) < 0.006
    assert sells[0]["price"] == 0.85  # 成交金额展示为 RAW 真实价


def test_row_without_adj_price_treated_as_suspension():
    """缺 HFQ 价的行(未完成迁移的脏状态)视同停牌: 不产生信号、不可成交。"""
    closes = dip_closes()
    kl = kline_from(closes, opens={121: 0.90})
    for d in (DATES[120], DATES[121]):
        kl[d]["aclose"] = None
    res = run_backtest(DATES, {"A": kl}, {"A": snap("A")}, pe_const(["A"]), idle_yield_pct=0.0)
    assert not [t for t in res["trade_log"] if t["action"] == "BUY"]  # 信号日缺 HFQ → 不出信号
