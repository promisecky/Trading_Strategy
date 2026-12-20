from __future__ import annotations

import copy

from tests.test_value_engine import AS_OF, base_snapshot
from value.engine import (
    activity_series,
    build_pool,
    buy_signals,
    cooldown_active,
    is_pool_rebuild_day,
    sell_signals,
)


def _q(code, close, prev_close=None, bias=None, z=None, pe=None, ind="食品饮料", act=None):
    return {
        "code": code,
        "close": close,
        "prev_close": prev_close if prev_close is not None else close,
        "bias": bias,
        "z": z,
        "pe_ttm": pe,
        "industry": ind,
        "act": act,
    }


def test_sell_priority_and_rules():
    pos = {"A": {"cost": 10.0}, "C": {"cost": 10.0}, "D": {"cost": 10.0}}
    quotes = {
        "A": _q("A", 8.8, bias=1.2),  # ①(8.8 ≤ 9.2)+③ 同触 → ①
        "C": _q("C", 10.5, bias=1.08),  # ③
        "D": _q("D", 10.5, bias=1.0),  # 不触发
    }
    sig = {s["code"]: s for s in sell_signals(pos, quotes)}
    assert sig["A"]["rule"] == 1
    assert sig["C"]["rule"] == 3
    assert "D" not in sig
    # ② 移动止盈: 首日+20%激活不卖, 次日自高点回落≥4% 卖; 与③同触时②优先
    posB = {"B": {"cost": 10.0}}
    assert sell_signals(posB, {"B": _q("B", 12.0)}) == []  # 激活, 无信号
    assert posB["B"]["armed"] and posB["B"]["max_close"] == 12.0
    sig2 = {s["code"]: s for s in sell_signals(posB, {"B": _q("B", 11.4, bias=1.2)})}  # 回落+③同触
    assert sig2["B"]["rule"] == 2


def test_dynamic_stop_quiet_vs_heavy():
    """缩幅阴跌(水位0.3)→ s=0.92-0.04×0.7=0.892 抗洗盘; 放幅急跌(水位2.0)→ s=0.92+0.05×0.5=0.945 砍出货。"""
    pos = {"Q": {"cost": 10.0}, "H": {"cost": 10.0}}
    sig = {s["code"]: s for s in sell_signals(pos, {"Q": _q("Q", 8.95, act=0.3), "H": _q("H", 8.95, act=2.0)})}
    assert "Q" not in sig  # 8.95 > 8.92 → 宽限
    assert sig["H"]["rule"] == 1  # 8.95 ≤ 9.45 → 收紧


def test_trailing_cap30():
    pos = {"X": {"cost": 10.0}}
    sell_signals(pos, {"X": _q("X", 11.0)})  # 恰好 +10% → 激活(v3.1 激活线 1.10 边界)
    assert pos["X"]["armed"]
    sig = sell_signals(pos, {"X": _q("X", 13.0)})  # +30% 封顶
    assert sig[0]["rule"] == 2


def test_trailing_arm_boundary_below():
    """对抗性: +9.9% 差一分不激活(v3.1 激活线 1.10), 不产生任何止盈状态与信号。"""
    pos = {"Y": {"cost": 10.0}}
    assert sell_signals(pos, {"Y": _q("Y", 10.99)}) == []
    assert not pos["Y"].get("armed")
    # 未激活时即使从高点回落也不触发②(无 max_close 追踪)
    assert sell_signals(pos, {"Y": _q("Y", 10.2)}) == []


def test_activity_series_trailing_only():
    r = [0.02] * 100
    a1 = activity_series(r)
    r2 = list(r)
    r2[99] = 0.5
    a2 = activity_series(r2)
    assert a1[50] == a2[50]  # 未来幅度变化不影响历史水位(无前视)
    assert a1[99] != a2[99]


# ---------------------------------------------------------------- 买入规则


def test_buy_main_and_falling_knife():
    q = _q("A", 10.0, prev_close=9.9, bias=0.88, pe=10.0)
    assert buy_signals([q], 1, set())[0]["kind"] == "main"
    knife = _q("A", 10.0, prev_close=10.0, bias=0.80, pe=10.0)  # 收盘未 > 昨收
    assert buy_signals([knife], 1, set()) == []


def test_buy_main_boundary():
    ok = _q("A", 10.0, prev_close=9.9, bias=0.88, pe=10.0)
    no = _q("B", 10.0, prev_close=9.9, bias=0.8801, z=-0.5, pe=10.0)  # 主拒, z 不够侧门
    assert [p["code"] for p in buy_signals([ok, no], 2, set())] == ["A"]


def test_buy_side_only_when_no_main_and_free_slot():
    side = _q("S", 10.0, prev_close=9.9, bias=0.89, z=-2.0, pe=10.0)
    assert buy_signals([side], 1, set())[0]["kind"] == "side"
    assert buy_signals([side], 0, set()) == []  # 无空槽
    main = _q("M", 10.0, prev_close=9.9, bias=0.87, pe=10.0)
    picks = buy_signals([side, main], 2, set())  # 有主信号 → 侧门不启用
    assert [p["code"] for p in picks] == ["M"]


def test_buy_sort_by_bias_not_z():
    deep = _q("DEEP", 10.0, prev_close=9.9, bias=0.84, z=-0.5, pe=10.0)
    shallow = _q("SHAL", 10.0, prev_close=9.9, bias=0.86, z=-3.0, pe=10.0)  # z 更极端但 bias 更浅
    picks = buy_signals([shallow, deep], 2, set())
    assert [p["code"] for p in picks] == ["DEEP", "SHAL"]


def test_buy_pe_industry_gate():
    # 行业 3 只 + 候选: 中位取含候选的池内正PE中位([10,12,14,x]→13) → 闸 15.6
    peers = [_q("P1", 10, pe=10.0), _q("P2", 10, pe=12.0), _q("P3", 10, pe=14.0)]
    cand = _q("C", 10.0, prev_close=9.9, bias=0.85, pe=16.0)
    assert buy_signals(peers + [cand], 1, set()) == []
    cand_ok = _q("C", 10.0, prev_close=9.9, bias=0.85, pe=14.3)
    assert [p["code"] for p in buy_signals(peers + [cand_ok], 1, set())] == ["C"]
    # 行业不足 3 只 → 跳过该闸
    cand2 = _q("C", 10.0, prev_close=9.9, bias=0.85, pe=30.0, ind="稀有行业")
    assert [p["code"] for p in buy_signals([cand2], 1, set())] == ["C"]


def test_buy_cooldown_ignored():
    q = _q("A", 10.0, prev_close=9.9, bias=0.80, pe=10.0)
    assert buy_signals([q], 1, {"A"}) == []


# ---------------------------------------------------------------- 日历/冷却


def test_pool_rebuild_day():
    dates = ["2024-03-29", "2024-04-01", "2024-04-02", "2024-05-06", "2024-06-03"]
    assert not is_pool_rebuild_day(dates, 0)
    assert is_pool_rebuild_day(dates, 1)
    assert not is_pool_rebuild_day(dates, 2)
    assert not is_pool_rebuild_day(dates, 3)
    assert not is_pool_rebuild_day(dates, 4)
    jan = ["2023-12-29", "2024-01-02"]
    assert is_pool_rebuild_day(jan, 1)


def test_cooldown_window():
    cd = {"A": 60}
    assert cooldown_active(cd, "A", 60)
    assert not cooldown_active(cd, "A", 61)
    assert not cooldown_active(cd, "B", 0)


def test_build_pool_excludes_failing():
    good = base_snapshot(code="600001")
    bad = base_snapshot(code="600002", pe_ttm=30.0)
    pool = build_pool([good, bad], AS_OF)
    assert [p["code"] for p in pool] == ["600001"]


def _snapshot_copy():
    return copy.deepcopy(base_snapshot())
