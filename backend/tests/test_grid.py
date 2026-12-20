"""日K网格工作台引擎单测: 验收样例(603009 五条线/每格 400 股) + 关键规则手算对照。

验收数据固化为 tests/fixtures/grid_603009.json(不复权日K + 核实前收), 保证
"同一行情快照下"可复现: 定价 2024-12-19~2025-12-18, 回放自 2025-12-30,
默认本金 10 万与默认费率。
"""

from __future__ import annotations

import json
from pathlib import Path

from grid import config
from grid.engine import (
    Bar,
    Fees,
    analyze_breaks,
    build_plan,
    buy_cash,
    floor_tick,
    pct_linear,
    price_grid,
    replay,
    sell_cash,
    size_position,
    trend_check,
)
from grid.sources import _parse_suggest, _py

FIXTURE = Path(__file__).parent / "fixtures" / "grid_603009.json"


def _load_bars() -> list[Bar]:
    d = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return [
        Bar(date=r[0], open=r[1], high=r[2], low=r[3], close=r[4], prev_close=r[5], adj_factor=r[6] or 1.0)
        for r in d["rows"]
    ]


def _days(bars: list[Bar]) -> list[str]:
    return [b.date for b in bars]


def test_percentile_linear_matches_numpy_default():
    vals = sorted([38.80, 38.80, 38.84, 39.0])
    # k=(4-1)*0.5=1.5 → 38.80*0.5 + 38.84*0.5
    assert pct_linear(vals, 0.5) == 38.82
    assert pct_linear(vals, 0.0) == 38.80
    assert pct_linear(vals, 1.0) == 39.0


def test_floor_tick_keeps_grid_inside_amplitude():
    # 验收样例: 波幅 15.18 ÷ 4 = 3.795 → 向下取整 3.79(四舍五入会画到 3.80)
    assert floor_tick(3.795, 0.01) == 3.79
    assert floor_tick(3.0, 0.001) == 3.0
    assert floor_tick(0.0009, 0.001) == 0.0


def test_acceptance_lines_and_lot_size():
    """验收: 五条参考线 33.03/36.82/40.61/44.40/48.19, 每格 400 股; 真实跳空不拒选区。"""
    bars = _load_bars()
    plan = build_plan(
        bars,
        _days(bars),
        100_000.0,
        Fees.for_kind("stock"),
        "stock",
        0.01,
        "2024-12-19",
        "2025-12-18",
        "2025-12-30",
    )
    assert plan["can_price"] is True
    grid = plan["grid"]
    assert [round(x, 2) for x in grid["lines"]] == [33.03, 36.82, 40.61, 44.40, 48.19]
    assert grid["anchor"] == 40.61
    assert grid["d"] == 3.79
    assert grid["n_grid"] == 4 and grid["width_coef"] == 1.0
    assert plan["sizing"]["qty"] == 400
    assert plan["sizing"]["base_shares"] == 800
    # 2025-04-07 为真实跳空(前收已核实一致): 保留波动, 不拦截
    assert any(g["date"] == "2025-04-07" for g in plan["breaks"]["real_gaps"])
    assert plan["breaks"]["blocks"] == []
    # 默认止损(跌破下沿线 5%)在该段未被触发, 验收口径不受影响
    assert plan["stop"] == {"mode": "line", "pct": 0.05, "keep_lots": 0}
    assert plan["replay"]["ok"] is True and plan["replay"]["stop_triggered"] is False


def test_size_rejects_one_more_lot():
    bars = [b for b in _load_bars() if b.date <= "2025-12-18"]
    grid = price_grid(bars, 4, 1.0, 0.01)
    fees = Fees.for_kind("stock")
    assert size_position(grid, 100_000.0, fees)["qty"] == 400
    # 500 股: 底仓 1000 股 + 两个下档各 500 股; 买满后跌穿网格下沿再跌 5% 清仓超过本金 12%
    center = grid["lines"][2]
    total = buy_cash(center, 1000, fees) + buy_cash(grid["lines"][1], 500, fees) + buy_cash(grid["lines"][0], 500, fees)
    liq = sell_cash(grid["lines"][0] * 0.95, 2000, fees)
    assert (total - liq) / 100_000.0 > config.SIZE_STRESS_LOSS_MAX


def test_trend_exclusion_blocks_obvious_uptrend():
    up = [Bar(date=f"2025-01-{i + 1:02d}", open=10 + i, high=10.5 + i, low=9.5 + i, close=10 + i) for i in range(20)]
    grid = price_grid(up, 4, 1.0, 0.01)
    assert trend_check(up, grid)["ok"] is False


def test_unverifiable_gap_blocks_selection():
    bars = [
        Bar(date="2025-01-02", open=10.0, high=10.2, low=9.9, close=10.0, prev_close=None),
        Bar(date="2025-01-03", open=9.0, high=9.1, low=8.8, close=9.0, prev_close=None),
    ]
    res = analyze_breaks(bars, "stock")
    assert res["blocks"] and res["blocks"][0]["date"] == "2025-01-03"


def _manual_grid() -> dict:
    return {
        "n_grid": 4,
        "width_coef": 1.0,
        "lines": [10.0, 11.0, 12.0, 13.0, 14.0],
        "d": 1.0,
        "low_ref": 10.0,
        "high_ref": 14.0,
        "amplitude": 4.0,
        "anchor": 12.0,
    }


def test_replay_strict_cross_single_fill_and_t_plus_one():
    """严格穿线(刚好触线不成交)、单日最多一档、开盘越线按开盘价、建仓当日不再交易。"""
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.3, low=11.9, close=12.1, prev_close=12.0),
        Bar(date="2025-01-03", open=12.0, high=12.1, low=11.0, close=11.05, prev_close=12.1),  # 刚好触 11 → 不成交
        Bar(date="2025-01-04", open=11.0, high=11.05, low=10.9, close=10.95, prev_close=11.05),  # 穿 11 → 买
        Bar(date="2025-01-05", open=11.0, high=12.05, low=11.0, close=12.0, prev_close=10.95),  # 穿 12 → 卖
    ]
    grid = _manual_grid()
    fees = Fees(commission=0.00025, min_commission=5.0, slippage=0.0003, stamp_tax=0.0005)
    res = replay(bars, grid, 100, 100_000.0, fees, trading_days=[b.date for b in bars])
    assert res["ok"] is True
    actions = [(t["date"], t["action"]) for t in res["trades"]]
    assert actions == [("2025-01-02", "BUY"), ("2025-01-04", "BUY"), ("2025-01-05", "SELL")]
    assert res["trades"][0]["kind"] == "base" and res["trades"][0]["shares"] == 200
    assert res["trades"][1]["price"] == 11.0
    assert res["trades"][2]["price"] == 12.0


def test_replay_entry_gate_refuses_chasing():
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.1, low=11.8, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=15.0, high=15.2, low=14.9, close=15.0, prev_close=12.0),
    ]
    res = replay(bars[1:], _manual_grid(), 100, 100_000.0, Fees.for_kind("stock"))
    assert res["ok"] is False and "不追价" in res["reason"]


def test_ambiguous_double_cross_skips_day():
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.2, low=11.9, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=12.0, high=13.5, low=10.5, close=12.5, prev_close=12.0),
        Bar(date="2025-01-06", open=12.5, high=12.6, low=12.4, close=12.5, prev_close=12.5),
    ]
    res = replay(bars, _manual_grid(), 100, 100_000.0, Fees.for_kind("stock"))
    assert res["ok"] is True
    assert res["ambiguous"] == 1
    assert len(res["trades"]) == 1  # 只有建仓


def test_keep_lots_stops_selling_at_floor():
    """保留底仓: 卖到剩余 keep_lots 格就不再卖(趋势里不完全踏空)。"""
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.2, low=11.9, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=12.0, high=13.2, low=12.0, close=13.0, prev_close=12.0),  # 穿 13 → 卖
        Bar(date="2025-01-06", open=13.0, high=14.2, low=13.0, close=14.0, prev_close=13.0),  # 穿 14 → 再卖
    ]
    fees = Fees.for_kind("stock")
    free = replay(bars, _manual_grid(), 100, 100_000.0, fees, keep_lots=0)
    keep = replay(bars, _manual_grid(), 100, 100_000.0, fees, keep_lots=1)
    assert sum(1 for t in free["trades"] if t["action"] == "SELL") == 2
    assert sum(1 for t in keep["trades"] if t["action"] == "SELL") == 1  # 底仓 2 格卖出 1 格后触底
    assert keep["position"]["shares"] == 100


def test_stop_line_liquidates_after_full_position():
    """跌破下沿线 5% 止损: 先把下档买满, 再跌穿止损线 → 收盘清仓并结束回放。"""
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.2, low=11.9, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=11.0, high=11.1, low=10.9, close=10.95, prev_close=12.0),
        Bar(date="2025-01-06", open=10.0, high=10.1, low=9.9, close=9.95, prev_close=10.95),
        Bar(date="2025-01-07", open=9.7, high=9.8, low=9.2, close=9.3, prev_close=9.95),
    ]
    fees = Fees.for_kind("stock")
    res = replay(bars, _manual_grid(), 100, 100_000.0, fees, stop_mode="line", stop_pct=0.05)
    assert res["ok"] is True and res["stop_triggered"] is True
    stop = res["trades"][-1]
    assert stop["kind"] == "stop" and stop["shares_after"] == 0
    assert stop["date"] == "2025-01-07" and stop["price"] == 9.3
    # 止损不计入「完整往返」
    assert res["metrics"]["round_trips"] == 0
    assert res["position"]["shares"] == 0


def test_stop_disabled_keeps_position():
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.2, low=11.9, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=9.0, high=9.1, low=8.8, close=8.9, prev_close=12.0),
    ]
    res = replay(bars, _manual_grid(), 100, 100_000.0, Fees.for_kind("stock"))
    assert res["ok"] is True and res["stop_triggered"] is False
    assert res["position"]["shares"] > 0


def test_lifo_pnl_on_round_trip():
    """卖出笔的本笔盈亏 = 卖出净回款 − LIFO 匹配到的买入成本(网格: 卖回刚买的那一格)。"""
    bars = [
        Bar(date="2025-01-02", open=12.0, high=12.2, low=11.9, close=12.0, prev_close=12.0),
        Bar(date="2025-01-03", open=12.0, high=12.1, low=10.9, close=11.0, prev_close=12.0),
        Bar(date="2025-01-06", open=11.0, high=12.2, low=11.0, close=12.1, prev_close=11.0),
    ]
    fees = Fees(commission=0.00025, min_commission=5.0, slippage=0.0003, stamp_tax=0.0005)
    res = replay(bars, _manual_grid(), 100, 100_000.0, fees)
    buys = [t for t in res["trades"] if t["action"] == "BUY"]
    sell = next(t for t in res["trades"] if t["action"] == "SELL")
    assert all(b["pnl"] is None for b in buys)
    cost = -buys[1]["cash_flow"]  # LIFO: 卖出的 100 股对盖最近一笔 11.00 的买入
    expect = sell["cash_flow"] - cost
    assert abs(sell["pnl"] - expect) < 0.02
    assert sell["pnl"] > 0 and sell["pnl_pct"] > 0.05  # 11.00 → 12.00 约 9% 毛利, 扣费后仍 >5%


SAMPLE_SUGGEST = (
    'var suggestvalue="sh000001,11,000001,sh000001,上证指数,,上证指数,99,1,,,,'
    ";sz000001,11,000001,sz000001,平安银行,,平安银行,99,1,ESG,,,"
    ";sh510300,203,510300,sh510300,沪深300ETF华泰柏瑞,,沪 深300ETF华泰柏瑞,99,1,,,,"
    ";of510300,22,510300,of510300,沪深300ETF华泰柏瑞,,沪深300ETF华泰柏瑞,99,1,,,,"
    ";sh688396,11,688396,sh688396,华润微,,华润微,99,1,,,,"
    ";sz399998,11,399998,sz399998,中证煤炭,,中证煤炭,99,1,,,,"
    ";bt,41,bt,bt,比特币,,比特币,99,1,,,,"
    '";'
)


def test_parse_suggest_filters_index_and_unsupported():
    """模糊搜索解析: 过滤指数/场外基金/境外品种, 去重, 科创板标不支持, 名称去高亮空格。"""
    items = _parse_suggest(SAMPLE_SUGGEST, 20)
    codes = [i["code"] for i in items]
    assert "000001" in codes and "510300" in codes
    assert codes.count("510300") == 1  # 203(场内) 与 22(场外) 同代码去重
    assert "上证指数" not in [i["name"] for i in items]  # sh000xxx 指数剔除
    assert "中证煤炭" not in [i["name"] for i in items]  # sz399xxx 指数剔除
    assert "比特币" not in [i["name"] for i in items]  # 非沪深品种剔除
    micro = next(i for i in items if i["code"] == "688396")
    assert micro["supported"] is False and "科创板" in micro["reason"]
    etf = next(i for i in items if i["code"] == "510300")
    assert etf["kind"] == "etf" and etf["supported"] is True
    assert etf["name"] == "沪深300ETF华泰柏瑞"  # 新浪高亮空格已去除


def test_pinyin_initials_for_search():
    """拼音首字母: 中文取首字母, 数字/字母段整段保留(沪深300ETF→hs300etfhtbr)。"""
    assert _py("蔚蓝锂芯")[0] == "wllx"
    assert _py("北特科技")[0] == "btkj"
    assert _py("沪深300ETF华泰柏瑞")[0] == "hs300etfhtbr"
    assert _py("180治理ETF交银")[0] == "180zletfjy"
    assert _py("贵州茅台")[0] == "gzmt"
