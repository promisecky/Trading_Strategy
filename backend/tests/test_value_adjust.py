"""价值回归 TR 复权重建对抗性测试: 乘除因子/送转/仿射反推/增量延伸/台阶保留。

背景(2026-11-21 审计): 腾讯 hfq 为仿射复权 hfq=F·raw+D(分红持现), 非除权日
收益=raw×k(k<1) — 收益空间改由 RAW+分红表重建乘除红利再投资 TR(value/adjust.py)。
核心不变量:
- 非事件日 TR 日收益 ≡ RAW 日收益(全收益铁律, 新浪乘法 hfq 终审同判据);
- 除权日 TR 日收益 ≡ (s·close+dps)/prev_close;
- F=aclose/close 除权日单调不减(衔接守卫沿用);
- 仿射 hfq 仅用于反推表外事件(k 斜率法), 缺失时 fail-open 仅表内重建。
"""

from __future__ import annotations

from value import adjust

ROWS = [
    ("2024-01-02", 10.0, 10.0, 10.1, 9.9),
    ("2024-01-03", 10.2, 10.4, 10.5, 10.1),
    ("2024-01-04", 9.9, 9.8, 10.0, 9.7),  # 除权日: raw 含跳降
    ("2024-01-05", 9.85, 10.0, 10.1, 9.8),
]
DIVS = [{"fiscal_year": 2023, "dps": 0.5, "split_factor": 1.0, "announce_date": "2023-06-01", "ex_date": "2024-01-04"}]


def _rows9(raw5):
    return [(d, o, c, h, l, o, c, h, l) for d, o, c, h, l in raw5]


def test_non_event_day_tr_return_equals_raw():
    """全收益铁律: 非除权日 TR 收益 ≡ RAW 收益(仿射 hfq 在此压缩, 正是要废黜的缺陷)。"""
    out, rep = adjust.rebuild_tr_rows(_rows9(ROWS), DIVS, None)
    for i in (1, 3):
        raw_ret = ROWS[i][2] / ROWS[i - 1][2] - 1
        tr_ret = out[i][6] / out[i - 1][6] - 1
        assert abs(tr_ret - raw_ret) < 1e-12
    assert rep["n_table"] == 1 and rep["n_implied"] == 0


def test_ex_day_factor_and_monotone_f():
    """除权日 factor=(s·c+dps)/prev; F=aclose/close 单调不减; 锚点首行 F≡1。"""
    out, _ = adjust.rebuild_tr_rows(_rows9(ROWS), DIVS, None)
    expect = (1.0 * ROWS[2][2] + 0.5) / ROWS[1][2]
    assert abs(out[2][6] / out[1][6] - expect) < 1e-12
    fs = [r[6] / r[2] for r in out]
    assert abs(fs[0] - 1.0) < 1e-12  # 锚点
    assert all(b >= a - 1e-12 for a, b in zip(fs, fs[1:]))  # 单调不减


def test_split_factor_continuity():
    """10送3: 除权日 raw 跳降但 TR 连续(factor=s·c/prev 剔除送转份额跳空)。"""
    raw = [
        ("2024-06-03", 30.0, 30.0, 30.2, 29.8),
        ("2024-06-04", 300 / 13, 300 / 13, 300 / 13 + 0.2, 300 / 13 - 0.2),  # 10送3 除权: 30/1.3
    ]
    divs = [{"fiscal_year": 2023, "dps": 0.0, "split_factor": 1.3, "announce_date": "", "ex_date": "2024-06-04"}]
    out, rep = adjust.rebuild_tr_rows(_rows9(raw), divs, None)
    assert abs(out[1][6] / out[0][6] - 1.0) < 1e-9  # 纯送转不产生收益
    assert rep["n_table"] == 1


def test_implied_event_from_affine_hfq():
    """表外分红(配股/漏表): 仿射 hfq 的 k 压缩补偿被反推为 implied factor。"""
    raw = [
        ("2024-01-02", 20.0, 20.0, 20.1, 19.9),
        ("2024-01-03", 20.5, 21.0, 21.1, 20.4),
        ("2024-01-04", 20.3, 20.4, 20.5, 20.3),  # 表外纯除权: raw 跌=dps/前收, hfq 持平
        ("2024-01-05", 20.5, 20.6, 20.7, 20.4),
        ("2024-01-08", 20.7, 20.9, 21.0, 20.6),
    ]
    # 直接构造仿射压缩模型: hfq_ret = k×raw_ret + k×uplift(事件日)
    k_true = 0.77
    hfq_seq = [60.0]
    for i in range(1, len(raw)):
        rr = raw[i][2] / raw[i - 1][2] - 1
        up = 0.6 / raw[i - 1][2] if i == 2 else 0.0
        hfq_seq.append(hfq_seq[-1] * (1 + k_true * (rr + up)))
    hfq = {d: v for d, v in zip([r[0] for r in raw], hfq_seq)}
    out, rep = adjust.rebuild_tr_rows(_rows9(raw), [], hfq)
    assert rep["n_implied"] == 1 and rep["implied_dates"] == ["2024-01-04"]
    # 重建 TR 在事件日的收益 ≈ 真实 (c+dps)/prev
    got = out[2][6] / out[1][6] - 1
    assert abs(got - ((raw[2][2] + 0.6) / raw[1][2] - 1)) < 0.01


def test_hfq_missing_fail_open():
    """hfq=None(镜像故障): 仅表内重建, 不崩不拒(旧死循环根除点)。"""
    out, rep = adjust.rebuild_tr_rows(_rows9(ROWS), DIVS, None)
    assert rep["k"] == 1.0 and len(out) == 4
    out2, _ = adjust.rebuild_tr_rows(_rows9(ROWS), [], None)
    assert all(abs(a[6] / b[6] - 1) < 1e-12 for a, b in zip(out2, _rows9(ROWS)))  # 无事件=TR≡RAW


def test_extract_implied_roundtrip():
    """已存 TR 的 F 台阶可抽回合成行 → 二次重建 bit-level 保持(增量自愈不丢配股烙印)。"""
    out, _ = adjust.rebuild_tr_rows(_rows9(ROWS), DIVS, None)
    synth = adjust.extract_implied_from_tr(out, [])
    assert [s["ex_date"] for s in synth] == ["2024-01-04"]
    again, _ = adjust.rebuild_tr_rows(
        [(r[0], r[1], r[2], r[3], r[4], r[1], r[2], r[3], r[4]) for r in out], synth, None
    )
    assert all(abs(a[6] - b[6]) / b[6] < 1e-6 for a, b in zip(again, out))  # 合成行 split 六位舍入带


def test_extend_tr_rows_continues_f_and_event():
    """增量: F 锚定库内末行; 窗口内除权日生效; 非事件日 TR≡RAW 延伸。"""
    base, _ = adjust.rebuild_tr_rows(_rows9(ROWS[:2]), [], None)
    prev = base[-1]
    new_raw = [("2024-01-04", 9.9, 9.8, 10.0, 9.7), ("2024-01-05", 9.85, 10.0, 10.1, 9.8)]
    ext = adjust.extend_tr_rows(prev, new_raw, DIVS)
    f_prev = prev[6] / prev[2]
    assert abs(ext[0][6] / ext[0][2] - f_prev * ((9.8 + 0.5) / 10.4) / (9.8 / 10.4)) < 1e-12
    assert abs(ext[1][6] / ext[0][6] - 10.0 / 9.8) < 1e-12  # 非事件日 ≡ RAW


def test_contaminated_raw_as_hfq_not_event():
    """污染行(hfq≡raw, 历史镜像 raw 冒充 hfq 落库): 不得反推为除权日(001965 实测教训:
    旧检测器把 10 个大涨跌日误刻成假台阶), 也不作 k 样本(否则 k 被拉向 1)。"""
    raw = [
        ("2024-01-02", 10.0, 10.0, 10.1, 9.9),
        ("2024-01-03", 10.1, 10.2, 10.3, 10.0),
        ("2024-01-04", 11.0, 11.22, 11.3, 11.1),  # +10% 且 hfq≡raw = 污染行
        ("2024-01-05", 11.2, 11.1, 11.3, 11.0),
        ("2024-01-08", 11.0, 11.05, 11.1, 10.9),
    ]
    k_true = 0.8
    seq = [30.0]
    for i in range(1, len(raw)):
        rr = raw[i][2] / raw[i - 1][2] - 1
        seq.append(seq[-1] * (1 + rr) if i == 2 else seq[-1] * (1 + k_true * rr))
    hfq = {d: v for d, v in zip([r[0] for r in raw], seq)}
    out, rep = adjust.rebuild_tr_rows(_rows9(raw), [], hfq)
    assert rep["n_implied"] == 0
    for i in range(1, len(raw)):  # 无事件: TR≡RAW 逐日成立
        assert abs(out[i][6] / out[i - 1][6] - raw[i][2] / raw[i - 1][2]) < 1e-12


def test_consolidate_events_merges_cash_and_split():
    """同除权日现金+送转多行合并: dps 求和, split 连乘。"""
    ev = adjust.consolidate_events(
        [
            {"ex_date": "2024-06-04", "dps": 0.45, "split_factor": 1.4},
            {"ex_date": "2024-06-04", "dps": 0.05, "split_factor": 1.0},
            {"ex_date": "", "dps": 9.9, "split_factor": 9.9},  # 无除权日忽略
        ]
    )
    assert ev == {"2024-06-04": [0.5, 1.4]}


def test_estimate_k_no_samples():
    """低波动序列(货币基金)无 |raw|>1% 样本 → k=1, 反推静默(fail-open)。"""
    assert adjust.estimate_k([0.0001, -0.0002], [0.0001, -0.0002], set()) == 1.0
