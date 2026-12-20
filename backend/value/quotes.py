from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from value import adjust
from value.config import KLINE_START_YEAR
from value.fundamentals import _DATE_RE, _RATIO_TOL, _symbol


def _kline_rows(d, symbol: str, fq: str, ws: str, we: str) -> list[tuple[str, float, float, float, float]]:
    """腾讯K线响应 → (日,开,收,高,低) 列表; 日期正则+窗口过滤, 非数值行拒收。
    键严格匹配请求口径(hfq→hfqday, 不复权→day), 绝不回退到其他口径的键 —
    静默回退会让 raw 冒充 hfq 落库(实测部分镜像对科创板 hfq 请求只返 day 键)。"""
    node = (d or {}).get("data", {}).get(symbol, {})
    rows = node.get("hfqday" if fq == "hfq" else "day") or []
    out = []
    for r in rows:
        if len(r) < 5 or not r[0] or not _DATE_RE.match(str(r[0])) or not (ws <= str(r[0]) <= we):
            continue  # 部分端点会多返回窗口前的行, 按窗口过滤
        try:
            vals = (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
        except (TypeError, ValueError):
            continue
        if min(vals) <= 0 or vals[2] < vals[3] or vals[0] <= 0:  # 正价 + 高≥低 + 收盘>0
            continue
        out.append((str(r[0]), *vals))
    return out


def _merge_pair(raw_rows, hfq_rows, divs: list[tuple[str, float]] | None) -> tuple[list[tuple], str]:
    """RAW/HFQ 按日归并 + 不变量校验(fail-closed, 破坏则整只拒收):
    1. 同日双价齐全且均为正, 高≥低, 逐日复权比 > 0;
    2. 窗口斜率校验(有显著除权且价差可辨时): F = Δhfq/Δraw 必须偏离 1 —
       实证腾讯 HFQ 为仿射复权 hfq = F×raw + D(茅台 F≈5.6, 天风 F≈1.29/D<0(配股),
       511880 F≈0.0113(份额折算)), 而 qfq 是斜率恒为 1 的减法复权(qfq = raw − 未来分红),
       故 |F−1|≤0.01 = qfq 混入/未复权 → 拒收;
    3. 存在显著分红(单笔 ≥1.5%)时, 复权比不得恒等于 1(防 hfq 静默退化成 raw;
       真 hfq 必在除权处累积因子使 ratio 分段变化, 而配股/折算可致 ratio 合法地 <1);
    4. 显著除权日分红补偿统计校验: HFQ日涨幅 − RAW日涨幅 应≈ dps/前收。
       实测两源存在噪声(东财 dps 口径/送转伴随/日期归并): 带内比例≥50%且均值方向为正即通过。
    注: ratio 绝对值≥1/恒定/单调均不可作不变量(仿射复权下 ratio = F + D/raw 随 raw 波动,
    配股可致 D<0 使 ratio<1, 基金份额折算使 ratio≈0.01); 锚点稳定性由跨窗口一致性实证保证。
    divs: [(ex_date, dps)]; 增量追加场景无除权信息传 None(跳过 2/3/4, 由衔接守卫兜底)。
    返回 (rows9, err)。"""
    hfq = {r[0]: r for r in hfq_rows}
    rows: list[tuple] = []
    ratios: list[float] = []
    for d, o, c, h, l in raw_rows:
        a = hfq.get(d)
        if a is None:
            continue  # 双端日期未对齐(罕见) → 弃该行, 不造单腿数据
        ao, ac, ah, al = a[1], a[2], a[3], a[4]
        if min(ao, ac, ah, al) <= 0 or ah < al:
            return [], f"{d} HFQ 非法值"
        ratio = ac / c
        if ratio <= 0:
            return [], f"{d} 复权比非正"
        ratios.append(ratio)
        rows.append((d, o, c, h, l, ao, ac, ah, al))
    if not rows:
        return [], "无归并行"
    ds = [r[0] for r in rows]
    by_d = {r[0]: r for r in rows}
    prev_of = {ds[i]: ds[i - 1] for i in range(1, len(ds))}
    # 显著分红 = 单笔 dps/前收 ≥ 1.5%(判别力阈值, 与补偿校验一致)
    sig: list[tuple[str, float, float]] = []  # (ex, dps, theory)
    for e, dps in divs or []:
        p = prev_of.get(e)
        if not (dps > 0) or p is None or not (ds[0] <= e <= ds[-1]):
            continue
        theory = dps / by_d[p][2]
        if theory >= 0.015:
            sig.append((e, dps, theory))
    if sig:
        # 斜率校验: qfq = raw − S 斜率恒为1; 真 hfq 斜率 F 必偏离 1(每笔显著除权至少 +1.5%)
        d0, d1 = rows[0], rows[-1]
        draw = d1[2] - d0[2]
        if abs(draw) >= max(0.3, 0.1 * d0[2]):  # 价差可辨才做斜率判定
            f_est = (d1[6] - d0[6]) / draw
            if abs(f_est - 1.0) <= 0.01:
                return [], f"窗口斜率 {f_est:.4f}≈1(qfq 混入/未复权序列嫌疑)"
        if max(ratios) - min(ratios) <= 0.002 and abs(ratios[-1] - 1.0) <= _RATIO_TOL:
            # 复权比恒等于 1 = hfq 从未复权(真 hfq 在除权处必产生 ratio 分段;
            # 天风证券配股致 ratio 0.82~1.16 波动、511880 折算致 ratio≈0.0113 均合法)
            return [], f"窗口内 {len(sig)} 次显著除权但复权比恒为1(hfq 端退化成 raw)"
    comps: list[tuple[float, float, float]] = []  # (实际补偿, 理论补偿, 除权日raw涨跌)
    for ex, dps, theory in sig:
        p = prev_of[ex]
        raw_ret = by_d[ex][2] / by_d[p][2] - 1
        hfq_ret = by_d[ex][6] / by_d[p][6] - 1
        comp = hfq_ret - raw_ret
        comps.append((comp, theory, raw_ret))
    if comps:
        # 带内 = 补偿方向正确且量级合理。上界 = max(theory+0.30, −raw_ret+0.03):
        # 送转伴随除权时 raw 跳降含送转份额(实测拓普/博腾 comp≈+32%), 而 hfq 不跌 →
        # comp ≈ −raw_ret, 用 raw 实际跌幅自适应放宽; 伪 hfq(comp≈0)仍被下界拒收
        in_band = sum(1 for c, t, rr in comps if 0.35 * t - 0.004 <= c <= max(t + 0.30, -rr + 0.03))
        mean_comp = sum(c for c, _, _ in comps) / len(comps)
        if mean_comp <= 0 or in_band * 2 < len(comps):
            return [], (
                f"分红补偿校验失败: 带内 {in_band}/{len(comps)}, 均值{mean_comp:+.4f}"
                "(hfq 未剔除除权跳降, 疑似伪 hfq/未复权序列)"
            )
    return rows, ""


def _fetch_kline_pair(code: str, divs: list[tuple[str, float]] | None = None) -> list[tuple]:
    """全窗口 RAW+腾讯HFQ 双价K线(511880 闲钱基金专用: 计息用 hfq 收盘比, 个股已改 _fetch_kline_tr)。
    窗口语义: 上市前的连续空窗(无键/无行)合法; 有数据窗口之后再现缺失 = 中途残缺 → 整只拒。
    任一块真失败或不变量破坏返回 [](fail-closed, 避免残缺/污染序列落库)。"""
    symbol = _symbol(code)
    start = datetime(KLINE_START_YEAR, 1, 1)
    end = datetime.now()
    windows: list[tuple[str, str]] = []
    cur = start
    while cur <= end:
        win_end = min(cur + timedelta(days=850), end)
        windows.append((cur.strftime("%Y-%m-%d"), win_end.strftime("%Y-%m-%d")))
        cur = win_end + timedelta(days=1)
    raw_resp, hfq_resp = [], []
    for ws, we in windows:
        raw_resp.append(_tencent_kline(symbol, ws, we, fq=""))
        hfq_resp.append(_tencent_kline(symbol, ws, we, fq="hfq"))
        time.sleep(0.3)  # 限流: 风控敏感, 不宜提速(曾触发 501 封锁)

    def collect(resps: list, fq: str) -> list[tuple] | None:
        seen_data = False
        rows: list[tuple] = []
        for (ws, we), d in zip(windows, resps):
            r = _kline_rows(d, symbol, fq, ws, we) if d is not None else []
            if r:
                seen_data = True
                rows += r
            elif seen_data:
                return None  # 有数据后的缺失窗口 = 中途残缺, 整只拒收
        return rows if seen_data else None

    raw_all = collect(raw_resp, "")
    hfq_all = collect(hfq_resp, "hfq")
    if not raw_all or not hfq_all:
        print(f"[value-fetch] {code} 双价拉取失败(raw={'ok' if raw_all else '缺'} hfq={'ok' if hfq_all else '缺'})")
        return []
    rows, err = _merge_pair(raw_all, hfq_all, divs)
    if err:
        print(f"[value-fetch] {code} 双价校验失败: {err}")
        return []
    return rows


def _fetch_kline_tr(code: str, div_rows: list[dict] | None = None) -> list[tuple]:
    """全窗口 RAW K线 + 本地 TR 复权重建(按 850 自然日分块规避单次~640根上限)。
    RAW 缺窗/真失败 → [](fail-closed); hfq 为可选交叉验证源(反推配股等表外事件),
    首窗即 KeyMissing/501 则整只放弃 hfq 请求(省限流), 仅表内重建(fail-open) —
    科创板镜像缺 hfqday 键不再阻塞抓取(旧死循环根除)。"""
    symbol = _symbol(code)
    start = datetime(KLINE_START_YEAR, 1, 1)
    end = datetime.now()
    windows: list[tuple[str, str]] = []
    cur = start
    while cur <= end:
        win_end = min(cur + timedelta(days=850), end)
        windows.append((cur.strftime("%Y-%m-%d"), win_end.strftime("%Y-%m-%d")))
        cur = win_end + timedelta(days=1)

    def collect_raw(resps: list) -> list[tuple] | None:
        seen_data = False
        rows: list[tuple] = []
        for (ws, we), d in zip(windows, resps):
            r = _kline_rows(d, symbol, "", ws, we) if d is not None else []
            if r:
                seen_data = True
                rows += r
            elif seen_data:
                return None  # 有数据后的缺失窗口 = 中途残缺, 整只拒收
        return rows if seen_data else None

    raw_resp: list = []
    hfq_resp: list = []
    hfq_alive = True
    for ws, we in windows:
        raw_resp.append(_tencent_kline(symbol, ws, we, fq=""))
        if hfq_alive:
            d = _tencent_kline(symbol, ws, we, fq="hfq")
            hfq_resp.append(d)
            if d is None:
                hfq_alive = False
        time.sleep(0.3)  # 限流: 风控敏感, 不宜提速(曾触发 501 封锁)
    raw_all = collect_raw(raw_resp)
    if not raw_all:
        print(f"[value-fetch] {code} RAW K线拉取失败(全窗失败或中途残缺)")
        return []
    hfq_map: dict[str, float] = {}
    for (ws, we), d in zip(windows, hfq_resp):
        for r in _kline_rows(d, symbol, "hfq", ws, we) if d is not None else []:
            hfq_map[r[0]] = r[2]
    rows9 = [(d, o, c, h, l, o, c, h, l) for d, o, c, h, l in raw_all]
    rebuilt, rep = adjust.rebuild_tr_rows(rows9, div_rows or [], hfq_map or None)
    if rep["n_implied"]:
        print(
            f"[value-fetch] {code} TR重建: hfq 反推表外事件 {rep['n_implied']} 个(k={rep['k']}) {rep['implied_dates'][:6]}"
        )
    return rebuilt


# 腾讯行情多源: 主域被风控(501)时轮换镜像端点; fq=""为不复权, "hfq"为后复权
_TENCENT_HOSTS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get",
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
)


def _tencent_kline(symbol: str, start: str, end: str, fq: str = ""):
    """多镜像轮换: 请求异常或响应缺少目标口径键(hfq→hfqday / 不复权→day)都视为
    该端点失败 → 试下一镜像(实测: 部分镜像对科创板 hfq 请求返 501 或缺 hfqday 键)。"""
    param = f"{symbol},day,{start},{end},650,{fq}"
    want = "hfqday" if fq == "hfq" else "day"
    last_err: Exception | str | None = None
    for base in _TENCENT_HOSTS:
        url = f"{base}?param={param}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                d = json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(0.5)
            continue
        node = (d or {}).get("data", {}).get(symbol, {})
        if node.get(want):
            return d
        last_err = f"响应缺 {want} 键(该镜像不支持此复权口径)"
        time.sleep(0.3)
    print(
        f"[value-fetch] tencent kline all hosts failed ({symbol} fq={fq or 'raw'}): {type(last_err).__name__ if isinstance(last_err, Exception) else 'KeyMissing'} {last_err}"
    )
    return None
