"""价值回归复权因子重建 — 乘除红利再投资 TR 取代腾讯仿射 hfq 作收益/信号空间。

背景(2026-11-21 对抗性审计): 腾讯 hfq 为仿射复权 hfq=F·raw+D(D=累计分红偏移,
即"分红持现"口径), 非除权日日收益=raw收益×k(k=raw/(raw+D/F)<1, 高股息股实测
0.55~0.93), 直接作收益/信号空间会系统性压缩回撤/夏普并把 bias/z 压向 1
(审计反事实: 年化12.3%/回撤-10.3% → 红利再投资口径 10.65%/-25.18%, 交易重合4/272)。

本模块以 RAW+分红表重建乘除 TR(锚点=首存行 F≡1, 与存储层"锚点稳定纯追加"兼容):
  factor_t = (s_t·close_t + dps_t)/close_{t-1}  — s=送转因子(10送3→1.3), dps=每股现金
  TR_t = Π factor; 复权价 a*_t = price_t × F_t, F_t = TR_t/close_t
  (除权日 uplift=factor/(close_t/close_{t-1})≥1 → F 分红日单调不减, 衔接守卫沿用)
表外事件(配股/分红表未及入库)在有仿射 hfq 时按其斜率法反推(ETF 模块同源方法):
  k = median(hfq_ret/raw_ret | |raw_ret|>1% 且非事件日);
  |hfq_ret − k·raw_ret|/k > 阈值且不在表内 → implied factor = 1 + 该补偿/k。
hfq 缺失(镜像故障/科创板缺 hfqday 键)降级为仅表内重建(fail-open, 表为主源),
由此根除"hfq 通道死 → 个股永久停更"的死循环。
"""

from __future__ import annotations

from statistics import median

_EPS = 1e-9


def consolidate_events(div_rows: list[dict]) -> dict[str, list[float]]:
    """分红行 → {ex_date: [dps合计, 送转因子连乘]}。无 ex_date/全零的行忽略。"""
    out: dict[str, list[float]] = {}
    for d in div_rows or []:
        ex = d.get("ex_date") or ""
        dps = d.get("dps") or 0.0
        split = d.get("split_factor") or 1.0
        if not ex or (dps <= 0 and abs(split - 1.0) < _EPS):
            continue
        agg = out.setdefault(ex, [0.0, 1.0])
        agg[0] += dps
        agg[1] *= split
    return out


def _rets(rows: list[tuple]) -> tuple[list[float | None], list[float | None]]:
    """逐日 raw 收益序列(首日 None); hfq 收益由调用方按 hfq map 单独算。"""
    out: list[float | None] = [None]
    for i in range(1, len(rows)):
        p, c = rows[i - 1][2], rows[i][2]
        out.append(c / p - 1 if p and p > 0 else None)
    return out, out


def estimate_k(raw_rets: list[float | None], hfq_rets: list[float | None], exclude: set[int]) -> float:
    """仿射压缩系数 k=hfq_ret/raw_ret 的中位数(仅 |raw_ret|>1% 非事件日样本)。
    无样本(货币基金等低波动序列)返回 1.0=不做反推(隐含事件检测自动静默)。"""
    samp = [
        h / r
        for i, (r, h) in enumerate(zip(raw_rets, hfq_rets))
        if i not in exclude and r is not None and h is not None and abs(r) > 0.01
    ]
    return median(samp) if samp else 1.0


def rebuild_tr_rows(
    rows: list[tuple],
    div_rows: list[dict],
    hfq: dict[str, float] | None = None,
    implied_thr: float = 0.01,
) -> tuple[list[tuple], dict]:
    """RAW 九元行 → TR 九元行(RAW 五价原样, a* 四价=price×F)。

    rows: (date, open, close, high, low, aopen, aclose, ahigh, alow) 升序 —
      入参 a* 仅在全量重建场景被忽略(以 hfq map 形式另行注入旧仿射序列)。
    hfq: {date: 旧仿射 aclose}, 仅用于反推表外事件; None=仅表内重建。
    返回 (rows9', report{k, n_table, n_implied, implied_dates})。
    """
    n = len(rows)
    if n == 0:
        return [], {"k": 1.0, "n_table": 0, "n_implied": 0, "implied_dates": []}
    events = consolidate_events(div_rows)
    raw_rets, _ = _rets(rows)
    hfq_rets: list[float | None] = [None]
    for i in range(1, n):
        h0, h1 = (hfq or {}).get(rows[i - 1][0]), (hfq or {}).get(rows[i][0])
        hfq_rets.append(h1 / h0 - 1 if h0 and h1 and h0 > 0 else None)

    table_idx = {i for i in range(n) if rows[i][0] in events}
    # 污染日(hfq≡raw, 历史镜像 raw 冒充 hfq 落库的存量脏行): 既不作 k 样本也不作事件候选
    contam = (
        {
            i
            for i in range(1, n)
            if (raw := raw_rets[i]) is not None
            and (adjusted := hfq_rets[i]) is not None
            and abs(raw) > 0.01
            and abs(adjusted - raw) <= 0.02 * abs(raw)
        }
        if hfq
        else set()
    )
    k = estimate_k(raw_rets, hfq_rets, table_idx | contam) if hfq else 1.0
    implied: dict[str, float] = {}
    if hfq and k > 0:
        for i in range(1, n):
            r, h = raw_rets[i], hfq_rets[i]
            if i in table_idx or i in contam or r is None or h is None:
                continue
            # 事件签名: 真除权/送转/配股日 hfq 剔除跳降 → 近乎持平(|h|≤0.25|r|);
            # 大涨跌日 hfq 随 raw 同向运动(含 hfq≡raw 污染行)一律拒作事件 —
            # run1 教训: 001965/603156/601919 曾把高波动日误刻为假台阶
            if abs(h) > 0.25 * abs(r):
                continue
            uplift = (h - k * r) / k
            if abs(uplift) > implied_thr:
                f = 1 + uplift
                if 0.5 <= f <= 3.0:  # 送转/配股/漏分红的合理带; 带外=脏跳变, 不反推
                    implied[rows[i][0]] = f
        if implied:  # 剔除隐含事件日后再精炼一次 k(单轮足够, 与 ETF 模块同)
            k2 = estimate_k(raw_rets, hfq_rets, table_idx | contam | {i for i in range(n) if rows[i][0] in implied})
            if k2 > 0:
                k = k2
                implied = {}
                for i in range(1, n):
                    r, h = raw_rets[i], hfq_rets[i]
                    if i in table_idx or i in contam or r is None or h is None:
                        continue
                    if abs(h) > 0.25 * abs(r):
                        continue
                    uplift = (h - k * r) / k
                    if abs(uplift) > implied_thr:
                        f = 1 + uplift
                        if 0.5 <= f <= 3.0:
                            implied[rows[i][0]] = f

    out: list[tuple] = []
    tr = rows[0][2]  # 锚点: 首存行 F≡1 → TR_0 = close_0
    for i, (d, o, c, h, l, *_rest) in enumerate(rows):
        if i > 0:
            prev_c = rows[i - 1][2]
            if d in events:
                dps, split = events[d]
                factor = (split * c + dps) / prev_c if prev_c > 0 else c / prev_c
            elif d in implied:
                factor = (c / prev_c) * implied[d] if prev_c > 0 else implied[d]  # implied=超额补偿, 乘回 raw 收益
            else:
                factor = c / prev_c if prev_c > 0 else 1.0
            tr *= factor
        f = tr / c if c > 0 else 1.0
        out.append((d, o, c, h, l, o * f, tr, h * f, l * f))
    return out, {
        "k": round(k, 4),
        "n_table": len(table_idx),
        "n_implied": len(implied),
        "implied_dates": sorted(implied),
    }


def extract_implied_from_tr(rows: list[tuple], div_rows: list[dict], thr: float = 0.01) -> list[dict]:
    """从已存 TR 序列抽取非表内 F 台阶日 → 合成送转行(增量自愈全量重建时保留配股等表外事件)。

    已存 F=aclose/close 的日间台阶即历史反推/表内事件的烙印; 表内日跳过(精确 dps 优先),
    带外台阶(脏跳变)不合成。合成行 dps=0, split_factor=台阶值。"""
    events = consolidate_events(div_rows)
    out: list[dict] = []
    for i in range(1, len(rows)):
        d = rows[i][0]
        if d in events:
            continue
        c0, c1 = rows[i - 1][2], rows[i][2]
        a0, a1 = rows[i - 1][6], rows[i][6]
        if not (c0 > 0 and c1 > 0 and a0 > 0 and a1 > 0):
            continue
        step = (a1 / c1) / (a0 / c0)
        if abs(step - 1) > thr and 0.5 <= step <= 3.0:
            out.append(
                {
                    "fiscal_year": int(d[:4]),
                    "dps": 0.0,
                    "split_factor": round(step, 6),
                    "announce_date": "",
                    "ex_date": d,
                }
            )
    return out


def extend_tr_rows(prev_row: tuple, new_raw: list[tuple], div_rows: list[dict]) -> list[tuple]:
    """增量追加: 以库内末行 F 为锚延伸 TR(表内事件生效; 表外事件待下次全量重建自愈)。

    prev_row: 库内末行九元; new_raw: 新增 (date, o, c, h, l) 五元升序。
    返回九元行(a* = price×F), F 单调不减 → 衔接守卫(复权比带宽)沿用。"""
    events = consolidate_events(div_rows)
    f = (prev_row[6] / prev_row[2]) if prev_row[2] > 0 else 1.0
    tr = prev_row[2] * f
    prev_c = prev_row[2]
    out: list[tuple] = []
    for d, o, c, h, l in new_raw:
        if d in events and prev_c > 0:
            dps, split = events[d]
            tr *= (split * c + dps) / prev_c
        elif prev_c > 0:
            tr *= c / prev_c  # 非事件日: TR 随价延伸(F 不变)
        f = tr / c if c > 0 else f
        out.append((d, o, c, h, l, o * f, tr, h * f, l * f))
        prev_c = c
    return out
