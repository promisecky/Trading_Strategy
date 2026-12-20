from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from value.config import (
    COOLDOWN_DAYS,  # noqa: F401  (re-export for backtest/tests)
    DIV_MIN_LAST_RATIO,
    DIV_YEARS,
    DY_LOOKBACK_DAYS,
    DY_MIN_PCT,
    IND_MIN_COUNT,
    MCAP_MIN_YI,
    PE_MAX,
    PE_MIN,
    REAL_ESTATE_KEYWORDS,
    ROE_MIN_PCT,
    ROE_YEARS,
)


def _effective_dividends(dividends: list[dict], as_of: str) -> list[dict]:
    """仅计入预案公告日 ≤ as_of 的分红记录(防前视)。"""
    return [d for d in dividends if d.get("announce_date") and d["announce_date"] <= as_of and (d.get("dps") or 0) > 0]


def _effective_roes(roes: list[dict], as_of: str) -> list[dict]:
    """仅计入披露日 ≤ as_of 的 ROE 记录(防前视)。"""
    return [r for r in roes if r.get("disclose_date") and r["disclose_date"] <= as_of and r.get("roe") is not None]


def check_gates(snap: dict, as_of: str) -> list[dict]:
    """七道安检门逐条判定, 返回 [{gate, passed, reason}], 全部通过方可入池。"""
    gates: list[dict] = []

    # 1 连续分红: 最近 5 个已生效财年每年有分红 + 最新一年 ≥ 上年 50%
    divs = _effective_dividends(snap.get("dividends", []), as_of)
    by_fy: dict[int, float] = {}
    for d in divs:
        by_fy[d["fiscal_year"]] = by_fy.get(d["fiscal_year"], 0.0) + d["dps"]
    latest_fy = max(by_fy) if by_fy else None
    required = list(range(latest_fy - DIV_YEARS + 1, latest_fy + 1)) if latest_fy else []
    missing = [fy for fy in required if fy not in by_fy]
    ratio_ok = (
        latest_fy is not None
        and (latest_fy - 1) in by_fy
        and by_fy[latest_fy] >= by_fy[latest_fy - 1] * DIV_MIN_LAST_RATIO
    )
    passed = latest_fy is not None and not missing and ratio_ok
    reason = (
        f"近{DIV_YEARS}生效财年({required[0]}~{required[-1]})均分红且最新≥上年50%"
        if passed
        else (f"缺分红财年 {missing}" if missing else "最新一年分红<上年50%或无生效分红")
    )
    gates.append({"gate": "连续分红", "passed": passed, "reason": reason})

    # 2 盈利且不贵: 0 < PE(TTM) ≤ 20
    pe = snap.get("pe_ttm")
    passed = pe is not None and PE_MIN < pe <= PE_MAX
    gates.append(
        {"gate": "盈利且不贵", "passed": passed, "reason": f"PE(TTM)={pe if pe is not None else '缺'}需在(0,{PE_MAX}]"}
    )

    # 3 股息托底: 近 365 天除权分红总额 ÷ 当前价 > 3% (价格必须用不复权 RAW 口径, 调用方注入)
    price = snap.get("price") or 0
    cutoff = (datetime.strptime(as_of, "%Y-%m-%d") - timedelta(days=DY_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    dy_sum = sum(
        d["dps"]
        for d in snap.get("dividends", [])
        if d.get("ex_date") and cutoff < d["ex_date"] <= as_of and (d.get("dps") or 0) > 0
    )
    dy = (dy_sum / price * 100) if price > 0 else 0.0  # 非正价格 fail-closed → 0 → 拒
    passed = dy > DY_MIN_PCT
    gates.append({"gate": "股息托底", "passed": passed, "reason": f"滚动一年股息率 {dy:.2f}% 需 > {DY_MIN_PCT}%"})

    # 4 大盘股: 总市值 ≥ 300 亿
    mcap = snap.get("mcap_yi")
    passed = mcap is not None and mcap >= MCAP_MIN_YI
    gates.append(
        {
            "gate": "大盘股",
            "passed": passed,
            "reason": f"总市值 {mcap if mcap is not None else '缺'} 亿 ≥ {MCAP_MIN_YI}亿",
        }
    )

    # 5 非地产
    industry = snap.get("industry") or ""
    passed = not any(k in industry for k in REAL_ESTATE_KEYWORDS)
    gates.append({"gate": "非地产", "passed": passed, "reason": f"行业={industry or '缺'}"})

    # 6 盈利稳定: 最近 5 个已披露财年每年 ROE ≥ 10%
    roes = _effective_roes(snap.get("roes", []), as_of)
    r_by_fy = {r["fiscal_year"]: r["roe"] for r in roes}
    r_latest = max(r_by_fy) if r_by_fy else None
    r_required = list(range(r_latest - ROE_YEARS + 1, r_latest + 1)) if r_latest else []
    r_missing = [fy for fy in r_required if fy not in r_by_fy]
    r_low = [fy for fy in r_required if fy in r_by_fy and r_by_fy[fy] < ROE_MIN_PCT]
    passed = r_latest is not None and not r_missing and not r_low
    reason = (
        f"近{ROE_YEARS}披露财年({r_required[0]}~{r_required[-1]})ROE均≥{ROE_MIN_PCT}%"
        if passed
        else (f"缺ROE财年 {r_missing}" if r_missing else f"ROE<10% 财年 {r_low}")
    )
    gates.append({"gate": "盈利稳定", "passed": passed, "reason": reason})

    return gates


def build_pool(stocks: list[dict], as_of: str) -> list[dict]:
    """全过门入池, 返回 [{code, name, industry, gates}]。"""
    pool = []
    for snap in stocks:
        gates = check_gates(snap, as_of)
        if all(g["passed"] for g in gates):
            pool.append(
                {
                    "code": snap["code"],
                    "name": snap.get("name", snap["code"]),
                    "industry": snap.get("industry", ""),
                    "gates": gates,
                }
            )
    return sorted(pool, key=lambda p: p["code"])


# ---------------------------------------------------------------- 买卖信号


def _industry_pe_medians(quotes: list[dict]) -> dict[str, float]:
    """行业内正 PE 中位数; 行业样本 < IND_MIN_COUNT 不出中位数(跳过该闸)。"""
    groups: dict[str, list[float]] = {}
    for q in quotes:
        pe = q.get("pe_ttm")
        ind = q.get("industry") or ""
        if pe is not None and pe > 0 and ind:
            groups.setdefault(ind, []).append(pe)
    return {ind: statistics.median(v) for ind, v in groups.items() if len(v) >= IND_MIN_COUNT}
