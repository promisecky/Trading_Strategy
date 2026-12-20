"""扩展历史的覆盖审计和按年滚动的单品种比较，不读取未来年度收益。"""

from __future__ import annotations

from statistics import fmean, stdev

from selection import Candidates
from signals import CODES, DEDICATED
from study import metrics

from portfolio.analysis.focus.audit import audit
from portfolio.analysis.focus.book import Setup
from portfolio.analysis.focus.engine import Plan, run_book
from portfolio.analysis.focus.profiles import FAST, HOLD, NATIVE, PROFILE, YEAR, Asset, build_asset
from portfolio.analysis.research.prices import audit_window, continuous

FIRST = "2019-01-02"
SPECIAL = "2022-01-04"  # 仅供旧研究复现，独立预热与连续账本不使用此门槛
TRAIN = "2024-12-31"
LAST = "2026-12-15"
DIGEST = "b77b9301547b7198acbb15010af29e9a15ab944e5dcdef31a4e12f7cfce21a62"
HALTS = {("510150", "2021-05-28"), ("512100", "2022-09-02")}
ROUND_UP = {("510500", "2022-08-29"), ("512100", "2022-09-05")}
SOLO = Setup(slots=1, initial=100_000)
MIN_DAYS = 400
MIN_ROUNDS = 3
YEARS = 3
PENALTY = 0.5
PLANS = ("profile", "domain", "learn", "top3", "top5")
SIZES = {"top3": 3, "top5": 5}


def prepare(data: dict) -> tuple[dict[str, Asset], list[str]]:
    source = Candidates(data)
    return checked_assets(data, source, native_from=SPECIAL), [d for d in source.dates if d >= FIRST]


def checked_assets(data: dict, source: Candidates, *, native_from: str | None = None) -> dict[str, Asset]:
    """已按同一快照生成候选信号时复用该结果，统一校验 OHLC 和停牌日。"""
    assets = {}
    for c in CODES:
        bars = data["bars"][c]
        if not bars or not source.rows[c]:
            continue
        dates = [d for d in source.dates if d >= bars[0]["date"] and (c, d) not in HALTS]
        audit_window(bars, dates)
        if len(bars) != len(dates):
            raise ValueError(f"{c} 停牌记录与日历冲突")
        for b in bars:
            if b["high"] != b.get("check_high") or b["low"] != b.get("check_low"):
                raise ValueError(f"{c} 高低价未通过验证")
            if ("rounding" in b) != ((c, b["date"]) in ROUND_UP):
                raise ValueError(f"{c} 折算进位规则异常")
        native = source.stable[c] if c in DEDICATED else None
        if native is not None and native_from is not None:
            native = [t for t in native if t["date"] >= native_from]
        assets[c] = build_asset(c, bars, source.rows[c], native)
    return assets


def overview(result: dict) -> dict:
    stats = metrics(result["nav"], result["dates"])
    trades, ledger = result["trades"], result["ledger"]
    return {
        **stats,
        "buys": sum(t["action"] == "BUY" for t in trades),
        "exits": sum(t["action"] == "SELL" for t in trades),
        "avg_use": round(100 * fmean(x["exposure"] for x in ledger), 2),
        "cash_days": sum(not x["units"] for x in ledger),
        "max_positions": max(len(x["units"]) for x in ledger),
    }


def single(a: Asset, dates: list[str], rule: str) -> dict:
    plan = {d[:4]: {a.code: rule} for d in dates}
    book = run_book({a.code: a}, dates, plan, SOLO)
    audit(book, {a.code: a}, plan, SOLO)
    stats = overview(book)
    complete = stats["exits"]
    return {
        **stats,
        "score": round(stats["cagr"] + PENALTY * stats["mdd"], 4),
        "eligible": len(dates) >= MIN_DAYS and complete >= MIN_ROUNDS and rule != HOLD,
    }


def compare_one(a: Asset, dates: list[str], final: bool) -> dict:
    earliest = min(a.features, default="9999")
    sample = [d for d in dates if d >= earliest]
    if len(sample) < (2 if final else MIN_DAYS):
        return {}
    # 一旦纳入专属规则，所有规则的起点统一，以免把不同市场阶段的收益直接排名。
    common = [d for d in sample if d >= SPECIAL]
    native_ok = NATIVE in a.events and (len(common) >= MIN_DAYS or final)
    if native_ok:
        sample = common
    methods = [m for m in a.events if m != NATIVE or native_ok]
    if final:
        methods.append(HOLD)
    results = {m: single(a, sample, m) for m in methods}
    eligible = [m for m in methods if results[m]["eligible"]]
    best = max(eligible, key=lambda k: results[k]["score"]) if eligible else None
    return {"start": sample[0], "end": sample[-1], "days": len(sample), "rules": results, "winner": best}


def plans_for_year(previous: dict, year: str) -> dict[str, dict[str, str]]:
    profile = {c: PROFILE[c][2] for c in previous}
    domain = {c: NATIVE if c in DEDICATED else FAST for c in previous} if year >= SPECIAL[:4] else profile.copy()
    learned = profile.copy()
    scored = {}
    for c, entry in previous.items():
        if entry and entry["winner"]:
            learned[c] = entry["winner"]
            scored[c] = entry["rules"][learned[c]]["score"]
    top = []
    groups = set()
    for c in sorted(scored, key=lambda k: (-scored[k], k)):
        group = PROFILE[c][1]
        if scored[c] > 0 and group not in groups:
            top.append(c)
            groups.add(group)
    result = {"profile": profile, "domain": domain, "learn": learned}
    for key, n in SIZES.items():
        result[key] = {c: learned[c] for c in top[:n]} if scored else profile.copy()
    return result


def rolling(assets: dict[str, Asset], dates: list[str]) -> tuple[dict[str, Plan], dict]:
    plans: dict[str, Plan] = {k: {} for k in PLANS}
    history = {}
    for year in sorted({d[:4] for d in dates}):
        prior = [d for d in dates if int(year) - YEARS <= int(d[:4]) < int(year)]
        history[year] = {c: compare_one(a, prior, False) for c, a in assets.items()}
        for key, pool in plans_for_year(history[year], year).items():
            plans[key][year] = pool
    return plans, history


def individual(assets: dict[str, Asset], dates: list[str]) -> dict:
    results = {}
    for c, a in assets.items():
        result = compare_one(a, dates, True)
        prices = [b["close"] for b in continuous(list(a.bars.values()))]
        returns = [y / x - 1 for x, y in zip(prices, prices[1:])]
        sample = [d for d in dates if d >= min(a.features)]
        if sample[0] != result["start"]:
            result["long_price_rules"] = {r: single(a, sample, r) for r in [*a.events, HOLD] if r != NATIVE}
            result["long_start"] = sample[0]
        result.update(
            name=PROFILE[c][0],
            prior=PROFILE[c][2],
            group=PROFILE[c][1],
            raw_start=next(iter(a.bars)),
            raw_days=len(prices),
            raw_vol=round(stdev(returns) * YEAR**0.5, 4),
        )
        results[c] = result
    return results
