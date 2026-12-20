"""价值回归引擎对抗性测试: 门边界/防前视/指标暖机/买卖规则/槽位/冷却。"""

from __future__ import annotations

from value.engine import (
    activity_series,
    bias_series,
    build_pool,
    check_gates,
    z_series,
)

AS_OF = "2024-06-03"  # 季度重建日样例


def _div(fy, dps=1.0, ann=None, ex=None):
    return {
        "fiscal_year": fy,
        "dps": dps,
        "announce_date": ann or f"{fy + 1}-04-10",
        "ex_date": ex or f"{fy + 1}-06-01",
    }


def _roe(fy, roe=15.0, disc=None):
    return {"fiscal_year": fy, "roe": roe, "disclose_date": disc or f"{fy + 1}-04-20"}


def base_snapshot(**over):
    snap = {
        "code": "600000",
        "name": "测试白马",
        "industry": "食品饮料",
        "mcap_yi": 1000.0,
        "pe_ttm": 10.0,
        "price": 20.0,  # 近365天分红 1.0 → 股息率 5%
        "dividends": [_div(fy) for fy in (2019, 2020, 2021, 2022, 2023)],
        "roes": [_roe(fy) for fy in (2019, 2020, 2021, 2022, 2023)],
    }
    snap.update(over)
    return snap


def _gate(snap, name):
    return next(g for g in check_gates(snap, AS_OF) if g["gate"] == name)


# ---------------------------------------------------------------- 七道门边界


def test_base_snapshot_passes_all_gates():
    assert all(g["passed"] for g in check_gates(base_snapshot(), AS_OF))
    assert build_pool([base_snapshot()], AS_OF)[0]["code"] == "600000"


def test_gates_resilient_to_dirty_rows():
    # 对抗性: 脏数据行(空 dps/空公告日/空 ROE, 真实抓取中送转行与未决议案会产生)不得崩溃,
    # 且脏行不参与任何门的计算(股息率仍由正常行决定)
    divs = [_div(fy) for fy in (2019, 2020, 2021, 2022, 2023)]
    divs.append({"fiscal_year": 2024, "dps": None, "announce_date": "", "ex_date": "2025-06-01"})
    divs.append(_div(2024, dps=1.0, ann="", ex="2025-06-01"))  # 公告日缺失 → 未生效, 忽略
    roes = [_roe(fy) for fy in (2019, 2020, 2021, 2022, 2023)]
    roes.append({"fiscal_year": 2024, "roe": None, "disclose_date": "2025-04-20"})
    snap = base_snapshot(dividends=divs, roes=roes)
    gates = check_gates(snap, AS_OF)
    assert len(gates) == 6
    assert _gate(snap, "股息托底")["passed"]
    assert _gate(snap, "连续分红")["passed"]
    assert _gate(snap, "盈利稳定")["passed"]
    assert build_pool([snap], AS_OF)[0]["code"] == "600000"


def test_gate_pe_boundaries():
    assert _gate(base_snapshot(pe_ttm=20.0), "盈利且不贵")["passed"]
    assert not _gate(base_snapshot(pe_ttm=20.01), "盈利且不贵")["passed"]
    assert not _gate(base_snapshot(pe_ttm=0.0), "盈利且不贵")["passed"]
    assert not _gate(base_snapshot(pe_ttm=-5.0), "盈利且不贵")["passed"]


def test_gate_dividend_cut_and_missing_year():
    divs = [_div(fy) for fy in (2019, 2020, 2021, 2022)] + [_div(2023, dps=0.4)]
    assert not _gate(base_snapshot(dividends=divs), "连续分红")["passed"]  # 0.4 < 1.0×50%
    divs_missing = [_div(fy) for fy in (2019, 2020, 2022, 2023)]  # 缺 2021
    assert not _gate(base_snapshot(dividends=divs_missing), "连续分红")["passed"]


def test_gate_dividend_yield_boundary():
    # 1.0 / price: price=33.44 → 2.99% 拒; price=33.33 → 3.0% 拒(需 >3); price=25 → 4% 过
    assert not _gate(base_snapshot(price=33.44), "股息托底")["passed"]
    assert _gate(base_snapshot(price=25.0), "股息托底")["passed"]


def test_gate_mcap_boundary():
    assert _gate(base_snapshot(mcap_yi=300.0), "大盘股")["passed"]
    assert not _gate(base_snapshot(mcap_yi=299.99), "大盘股")["passed"]


def test_gates_fail_closed_on_negative_price():
    """对抗性: 负价/零价注入时股息率与市值门必须拒绝(fail-closed), 不得因比值符号翻转而误放行。"""
    assert not _gate(base_snapshot(price=-5.0), "股息托底")["passed"]
    assert not _gate(base_snapshot(price=0.0), "股息托底")["passed"]
    assert not _gate(base_snapshot(mcap_yi=-1000.0), "大盘股")["passed"]


def test_gate_real_estate_excluded():
    assert not _gate(base_snapshot(industry="房地产开发"), "非地产")["passed"]
    assert not _gate(base_snapshot(industry="房地产服务"), "非地产")["passed"]
    assert _gate(base_snapshot(industry="银行"), "非地产")["passed"]


def test_gate_roe_boundary_and_missing():
    roes = [_roe(fy) for fy in (2019, 2020, 2021, 2022)] + [_roe(2023, roe=9.99)]
    assert not _gate(base_snapshot(roes=roes), "盈利稳定")["passed"]
    assert _gate(
        base_snapshot(roes=[_roe(fy) for fy in (2019, 2020, 2021, 2022)] + [_roe(2023, roe=10.0)]), "盈利稳定"
    )["passed"]
    roes_missing = [_roe(fy) for fy in (2019, 2020, 2021, 2023)]
    assert not _gate(base_snapshot(roes=roes_missing), "盈利稳定")["passed"]


def test_gate_no_lookahead_dividend_and_roe():
    """预案公告日/披露日晚于 as_of 的记录不得计入。"""
    divs = [_div(fy) for fy in (2019, 2020, 2021, 2022)] + [_div(2023, ann="2024-07-01")]
    assert not _gate(base_snapshot(dividends=divs), "连续分红")["passed"]
    roes = [_roe(fy) for fy in (2019, 2020, 2021, 2022)] + [_roe(2023, disc="2024-08-01")]
    assert not _gate(base_snapshot(roes=roes), "盈利稳定")["passed"]
    # 除权日晚于 as_of 不计入股息率
    divs_ex = [_div(fy) for fy in (2019, 2020, 2021, 2022)] + [_div(2023, ex="2024-06-20")]
    assert not _gate(base_snapshot(dividends=divs_ex, price=25.0), "股息托底")["passed"]


# ---------------------------------------------------------------- 指标暖机


def test_bias_warmup_and_value():
    closes = [2.0] * 119 + [1.76]
    b = bias_series(closes)
    assert all(x is None for x in b[:119])
    # 精确: MA = (119*2.0 + 1.76)/120
    ma = (119 * 2.0 + 1.76) / 120
    assert abs(b[119] - 1.76 / ma) < 1e-9


def test_z_warmup_and_hand_computed():
    bias = [1.0] * 249 + [0.5]
    z = z_series(bias)
    assert all(x is None for x in z[:249])
    # 手算: mean=0.998, var=(249×0.002²+0.498²)/250=0.000996, z=(0.5−0.998)/√0.000996≈−15.78
    assert z[249] is not None and abs(z[249] - (-15.78)) < 0.01
    # 常数序列标准差 0 → None
    assert z_series([1.0] * 250)[249] is None


def test_bias_series_rejects_nonpositive_prices():
    """对抗性(A1 根因): 负价/零价/NaN 视同缺失 — 污染窗口及其后 120 日整段不出值,
    根治旧版"只挡 ma==0"导致负价段 bias 算出 -100~+2400 的缺陷。"""
    closes = [10.0] * 130 + [-2.5] * 10 + [10.0] * 200
    b = bias_series(closes)
    assert b[129] is not None and abs(b[129] - 1.0) < 1e-9  # 污染前正常
    assert all(x is None for x in b[130:140])  # 负价段无值
    assert all(x is None for x in b[140:259])  # 负价滑出 MA120 窗口前(140+119)持续无值
    assert b[259] is not None and abs(b[259] - 1.0) < 1e-9  # 窗口洗净后恢复
    assert all(x is None for x in bias_series([0.0] * 200))  # 全零价 → 全 None
    nan_b = bias_series([float("nan")] * 130 + [10.0] * 130)  # NaN 不崩且视同缺失
    assert all(x is None for x in nan_b[:249]) and nan_b[259] is not None


def test_activity_series_rejects_dirty_ranges():
    """对抗性: 负幅度/NaN/inf(脏高低价)视同缺失, 不污染中位数窗口。"""
    r = [0.02] * 100
    dirty = list(r)
    dirty[50] = -3.0
    dirty[51] = float("nan")
    dirty[52] = float("inf")
    a = activity_series(dirty)
    assert a[99] is not None and abs(a[99] - 1.0) < 0.35  # 脏值被排除, 水位仍近 1(近5日均含脏值剔除后的均值)
    assert all(x is None for x in activity_series([-1.0] * 100))  # 全脏 → 全 None


# ---------------------------------------------------------------- 卖出优先级
