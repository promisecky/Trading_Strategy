"""ETF 一级市场份额流量：物化表 `etf_flow_daily` 的唯一生产者与只读查询模型。

业务作用：把每只**宽基** ETF 的日度份额变化折算成金额（净申赎 = Δ份额×未复权价），
用于观察大资金（国家队/机构）经由宽基 ETF 的进出行为痕迹。探索性研究功能，
不参与排名/策略计算，官方结算链不依赖本表。仅统计 `etf_category.category='broad'`，
行业主题/风格/跨境/债券等其他类别一律不入库。

口径（与 scripts/research_market_flows.py 一致，有回归测试锁定）：
- 只保留宽基（category='broad'）标的的行；
- Δ份额按 `etf_share_scale(method='split')` 还原：折算落在 (T-1, T] 区间时把 T-1
  乘回 ratio，拆分不算申购；折算落在区间内的行标记 split_adj=1；
- 每只基金首个份额发布日剔除（新发募集不是存量资金进出）；
- 金额 = Δ份额(亿份) × 当日未复权收盘（缺失回退最近一期），单位亿元。

分层：本模块只做 L1 → 派生事实的纯计算与读写，不 import application/api；
写入只经 `RefreshEtfFlows` 用例（TaskRunner 串行），读接口严格只读。

读模型：`daily_series`/`day_detail`/`range_stats` 给流量；`cost_and_chips` 用流量序列
反推单只宽基的移动加权估算成本线（价 vs 成本 → 判断被套/浮盈派发）与建仓筹码成本分布。
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

TABLE = "etf_flow_daily"

# 指数名 → 参考指数代码（成本线用指数点位表达，直接和指数走势可比）。
# 无对应指数日线时，退化为该堆内金额最大的单只基金价格作为参考基准（与指数等比）。
_INDEX_REF = {
    "沪深300": "000300",
    "上证50": "000016",
    "中证500": "000905",
    "中证1000": "000852",
    "中证2000": "932000",
    "科创50": "000688",
    "创业板": "399006",
    "创业板50": "399673",
    "科创100": "000698",
}
_NAME_SPLIT = re.compile(r"^(.*?)(?:ETF|指数)")


def _bucket_of(name: str) -> str:
    """从基金名提取指数堆：'沪深300ETF华泰柏瑞' → '沪深300'，'科创50ETF华夏' → '科创50'。"""
    m = _NAME_SPLIT.match(str(name or ""))
    label = (m.group(1) if m else str(name or "")).strip()
    return label or "其他"


def _load_inputs(conn: sqlite3.Connection, since: str, end: str | None) -> dict[str, Any]:
    limit_sql = " AND date <= ?" if end else ""
    params_tail = (end,) if end else ()
    shares = conn.execute(
        f"SELECT code, date, shares_yi FROM etf_shares "
        f"WHERE shares_yi > 0 AND date >= ?{limit_sql} ORDER BY code, date",
        ("2015-01-01", *params_tail),
    ).fetchall()
    prices = conn.execute(
        f"""SELECT code, date, CASE WHEN raw_close > 0 THEN raw_close ELSE close END px
            FROM etf_daily WHERE date >= ?{limit_sql} ORDER BY code, date""",
        (_buffer_start(since), *params_tail),
    ).fetchall()
    splits = conn.execute("SELECT code, date, ratio FROM etf_share_scale WHERE method='split'").fetchall()
    cats = dict(conn.execute("SELECT code, category FROM etf_category").fetchall())
    names = dict(conn.execute("SELECT code, name FROM etfs").fetchall())
    return {"shares": shares, "prices": prices, "splits": splits, "cats": cats, "names": names}


def _buffer_start(since: str) -> str:
    """价格回看缓冲：增量刷新需要区间起点前最近一期的价格。"""
    year, month, day = (int(x) for x in since.split("-"))
    month -= 1
    if month <= 0:
        month, year = 12, year - 1
    return f"{year:04d}-{month:02d}-{min(day, 28):02d}"


def _compute_rows(inputs: dict[str, Any], from_date: str) -> list[tuple]:
    """按基金逐日推导净申赎行；只产出 date > from_date 的记录（from_date='' 表示全量）。"""
    price_by_code: dict[str, list[tuple[str, float]]] = {}
    for code, day, px in inputs["prices"]:
        if px is None or float(px) <= 0:
            continue
        price_by_code.setdefault(str(code), []).append((str(day)[:10], float(px)))
    split_by_code: dict[str, list[tuple[str, float]]] = {}
    for code, day, ratio in inputs["splits"]:
        if ratio and float(ratio) > 0:
            split_by_code.setdefault(str(code), []).append((str(day)[:10], float(ratio)))

    rows: list[tuple] = []
    current_code: str | None = None
    prev_day: str | None = None
    prev_val = 0.0
    for code, day, val in inputs["shares"]:
        day = str(day)[:10]
        code = str(code)
        if code != current_code:
            current_code, prev_day, prev_val = code, None, 0.0
        if prev_day is not None and day > from_date:
            base = prev_val
            split_adj = 0
            for sd, ratio in split_by_code.get(code, ()):
                if prev_day < sd <= day:
                    base *= ratio
                    split_adj = 1
            delta = float(val) - base
            if abs(delta) > 1e-9:
                if inputs["cats"].get(code) != "broad":  # 只统计宽基，别的类别一律不入库
                    prev_day, prev_val = day, float(val)
                    continue
                px = _price_at(price_by_code.get(code, ()), day)
                if px is not None:
                    rows.append(
                        (
                            day,
                            code,
                            inputs["names"].get(code),
                            "broad",
                            round(delta, 6),
                            round(px, 6),
                            round(delta * px, 6),
                            split_adj,
                        )
                    )
        prev_day, prev_val = day, float(val)
    return rows


def _price_at(series: list[tuple[str, float]], day: str) -> float | None:
    """当日未复权收盘；缺失时回退最近一期（份额发布可能滞后于行情）。"""
    best: float | None = None
    for d, px in series:
        if d == day:
            return px
        if d < day:
            best = px
        else:
            break
    return best


def refresh(conn: sqlite3.Connection, full: bool = False, end: str | None = None, report: Any = None) -> dict[str, Any]:
    """重算并 upsert `etf_flow_daily`；full=True 全量重建，否则从已存最大日期增量。

    输入语义：end 限定统计截止日（默认不限）；写入仅覆盖本表，不触碰 L1 与官方表。
    输出：{"mode", "from", "rows"}。失败抛 sqlite3.Error，由 TaskRunner 记录。
    实现落点：application/commands/flows.py 的 RefreshEtfFlows 经 TaskRunner 调用。
    """
    latest = conn.execute("SELECT MAX(date) FROM etf_flow_daily").fetchone()[0]
    from_date = "" if full or not latest else str(latest)
    if report:
        report(f"份额流量重建 {'全量' if from_date == '' else '增量 ' + from_date}")
    inputs = _load_inputs(conn, since=from_date or "2015-01-05", end=end)
    rows = _compute_rows(inputs, from_date)
    if from_date == "":
        conn.execute(f"DELETE FROM {TABLE}")  # 全量重建先清空，剔除历史遗留的非宽基行
    conn.executemany(
        f"""INSERT OR REPLACE INTO {TABLE}
            (date, code, name, category, delta_shares_yi, price, amt_yi, split_adj)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )
    conn.commit()
    return {"mode": "full" if from_date == "" else "incremental", "from": from_date, "rows": len(rows)}


def daily_series(conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
    """按日的宽基净申赎汇总（只读）；供页面主图与悬停。"""
    rows = conn.execute(
        f"""SELECT date, SUM(amt_yi), SUM(delta_shares_yi), COUNT(*)
            FROM {TABLE} WHERE date BETWEEN ? AND ? GROUP BY date ORDER BY date""",
        (start, end),
    ).fetchall()
    return [
        {"date": d, "amt_yi": round(a or 0.0, 2), "delta_shares_yi": round(s or 0.0, 3), "codes": n}
        for d, a, s, n in rows
    ]


def day_detail(conn: sqlite3.Connection, day: str, limit: int = 8) -> dict[str, Any]:
    """单日宽基净申购/净赎回 TOP（只读）：悬停展开当天具体标的。"""
    top = conn.execute(
        f"""SELECT code, name, delta_shares_yi, amt_yi FROM {TABLE}
            WHERE date=? AND amt_yi > 0 ORDER BY amt_yi DESC LIMIT ?""",
        (day, limit),
    ).fetchall()
    bottom = conn.execute(
        f"""SELECT code, name, delta_shares_yi, amt_yi FROM {TABLE}
            WHERE date=? AND amt_yi < 0 ORDER BY amt_yi ASC LIMIT ?""",
        (day, limit),
    ).fetchall()
    fmt = lambda r: {  # noqa: E731
        "code": r[0], "name": r[1],
        "delta_shares_yi": round(r[2], 3), "amt_yi": round(r[3], 1),
    }
    return {"date": day, "top_in": [fmt(r) for r in top], "top_out": [fmt(r) for r in bottom]}


def range_stats(
    conn: sqlite3.Connection, start: str, end: str, top_n: int = 20
) -> dict[str, Any]:
    """区间统计（只读）：宽基累计、单基金累计 TOP 增/减、金额最大的单日。"""
    total = conn.execute(
        f"""SELECT SUM(amt_yi), SUM(delta_shares_yi), COUNT(DISTINCT date) FROM {TABLE}
            WHERE date BETWEEN ? AND ?""",
        (start, end),
    ).fetchone()
    by_code = conn.execute(
        f"""SELECT code, name, SUM(amt_yi) a, SUM(delta_shares_yi) FROM {TABLE}
            WHERE date BETWEEN ? AND ? GROUP BY code ORDER BY a DESC LIMIT ?""",
        (start, end, top_n),
    ).fetchall()
    worst = conn.execute(
        f"""SELECT code, name, SUM(amt_yi) a, SUM(delta_shares_yi) FROM {TABLE}
            WHERE date BETWEEN ? AND ? GROUP BY code ORDER BY a ASC LIMIT ?""",
        (start, end, top_n),
    ).fetchall()
    big_days = conn.execute(
        f"""SELECT date, SUM(amt_yi) FROM {TABLE} WHERE date BETWEEN ? AND ?
            GROUP BY date ORDER BY ABS(SUM(amt_yi)) DESC LIMIT 10""",
        (start, end),
    ).fetchall()
    fmt_code = lambda r: {  # noqa: E731
        "code": r[0], "name": r[1],
        "amt_yi": round(r[2] or 0.0, 1), "delta_shares_yi": round(r[3] or 0.0, 2),
    }
    return {
        "total_amt_yi": round(total[0] or 0.0, 1),
        "total_delta_shares_yi": round(total[1] or 0.0, 2),
        "trading_days": total[2] or 0,
        "top_in": [fmt_code(r) for r in by_code],
        "top_out": [fmt_code(r) for r in worst],
        "biggest_days": [{"date": d, "amt_yi": round(a or 0.0, 1)} for d, a in big_days],
    }


def _seed_shares_price(conn: sqlite3.Connection, code: str, start: str) -> tuple[float, float]:
    """区间起点前最近一期份额与未复权价，作为成本/筹码的基期存量（近似其成本=起点价）。"""
    sh = conn.execute(
        "SELECT shares_yi FROM etf_shares WHERE code=? AND date<? ORDER BY date DESC LIMIT 1",
        (code, start),
    ).fetchone()
    px = conn.execute(
        "SELECT CASE WHEN raw_close>0 THEN raw_close ELSE close END FROM etf_daily "
        "WHERE code=? AND date<? ORDER BY date DESC LIMIT 1",
        (code, start),
    ).fetchone()
    return (float(sh[0]) if sh and sh[0] else 0.0, float(px[0]) if px and px[0] else 0.0)


def cost_and_chips(
    conn: sqlite3.Connection, code: str, start: str, end: str, bins: int = 40
) -> dict[str, Any]:
    """单只宽基的移动加权估算成本线 + 建仓筹码成本分布（只读）。

    口径：
    - 成本：净申购把 Δ份额×当日价计入总成本；净赎回按当前均价减记（不影响剩余均价）；
      基期用区间起点前最近一期存量、按起点价近似其成本。绝对成本有基期误差，
      但浮盈摆动方向与"到高位派发"的行为规律稳健。
    - 筹码分布：净申购按成交价位堆入价格桶；净赎回按各桶占比等比削减（换手衰减近似）。
    输出：{series:[{date,price,avg_cost,shares}], chips:[{price_low,price_high,shares}],
          latest_price, latest_cost}。无流量数据时 series 为空。
    """
    flows = conn.execute(
        f"""SELECT date, delta_shares_yi, price FROM {TABLE}
            WHERE code=? AND date BETWEEN ? AND ? ORDER BY date""",
        (code, start, end),
    ).fetchall()
    if not flows:
        return {"code": code, "series": [], "chips": [], "latest_price": None, "latest_cost": None}

    seed_shares, seed_price = _seed_shares_price(conn, code, start)
    prices = [float(r[2]) for r in flows if r[2]]
    if seed_price:
        prices.append(seed_price)
    lo, hi = min(prices), max(prices)
    if hi <= lo:
        hi = lo + 1e-6
    width = (hi - lo) / bins

    def bucket(price: float) -> int:
        return min(bins - 1, max(0, int((price - lo) / width)))

    shares = seed_shares
    cost = seed_shares * seed_price
    chips = [0.0] * bins
    if seed_shares and seed_price:
        chips[bucket(seed_price)] += seed_shares

    series: list[dict[str, Any]] = []
    for day, delta, price in flows:
        delta = float(delta or 0.0)
        price = float(price) if price else None
        if price is None:
            continue
        if delta > 0:
            shares += delta
            cost += delta * price
            chips[bucket(price)] += delta
        elif delta < 0:
            avg = cost / shares if shares > 0 else price
            shares += delta  # delta<0
            cost += delta * avg
            held = sum(chips)
            if held > 0:
                factor = max(0.0, 1.0 + delta / held)
                chips = [c * factor for c in chips]
        avg_cost = cost / shares if shares > 0 else None
        series.append(
            {
                "date": str(day)[:10],
                "price": round(price, 4),
                "avg_cost": round(avg_cost, 4) if avg_cost else None,
                "shares": round(shares, 2),
            }
        )

    chips_out = [
        {
            "price_low": round(lo + i * width, 3),
            "price_high": round(lo + (i + 1) * width, 3),
            "shares": round(chips[i], 2),
        }
        for i in range(bins)
        if chips[i] > 1e-6
    ]
    latest = series[-1] if series else {}
    return {
        "code": code,
        "series": series,
        "chips": chips_out,
        "latest_price": latest.get("price"),
        "latest_cost": latest.get("avg_cost"),
    }


def _bucket_codes(conn: sqlite3.Connection, start: str, end: str) -> dict[str, list[tuple[str, float]]]:
    """区间内有流量的宽基按指数名归堆：label → [(code, 区间净申赎合计亿元), ...] 按金额绝对值降序。"""
    rows = conn.execute(
        f"""SELECT code, name, SUM(amt_yi) FROM {TABLE}
            WHERE date BETWEEN ? AND ? GROUP BY code, name""",
        (start, end),
    ).fetchall()
    buckets: dict[str, list[tuple[str, float]]] = {}
    for code, name, amt in rows:
        buckets.setdefault(_bucket_of(name), []).append((str(code), float(amt or 0.0)))
    for lst in buckets.values():
        lst.sort(key=lambda x: abs(x[1]), reverse=True)
    return buckets


def index_buckets(conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
    """可选指数堆列表（按区间净申赎金额绝对值排序），供前端选择器。"""
    buckets = _bucket_codes(conn, start, end)
    out = []
    for label, members in buckets.items():
        total = sum(a for _c, a in members)
        out.append({"label": label, "funds": len(members), "net_amt_yi": round(total, 1)})
    out.sort(key=lambda x: abs(x["net_amt_yi"]), reverse=True)
    return out


def _reference_levels(conn: sqlite3.Connection, label: str, codes: list[str], start: str, end: str) -> dict[str, float]:
    """指数堆的参考点位序列：优先指数日线，缺失则退化为堆内最大基金的价格。"""
    ref = _INDEX_REF.get(label)
    if ref:
        try:
            rows = conn.execute(
                "SELECT date, close FROM index_daily WHERE code=? AND date BETWEEN ? AND ? ORDER BY date",
                (ref, start, end),
            ).fetchall()
        except sqlite3.Error:
            rows = []
        if len(rows) >= 20:
            return {str(d)[:10]: float(v) for d, v in rows if v}
    if codes:  # 退化：用第一只（金额最大）基金的价格当基准
        rows = conn.execute(
            f"SELECT date, price FROM {TABLE} WHERE code=? AND date BETWEEN ? AND ? AND price>0 ORDER BY date",
            (codes[0], start, end),
        ).fetchall()
        return {str(d)[:10]: float(v) for d, v in rows if v}
    return {}


def cost_and_chips_by_index(
    conn: sqlite3.Connection, label: str, start: str, end: str, bins: int = 40
) -> dict[str, Any]:
    """按指数合并的移动加权成本线 + 筹码分布（成本/筹码以指数点位表达）。

    口径：
    - 堆内所有宽基逐日净申赎折成金额后合并（money 可跨基金相加，份额不可）；
    - 成本以指数点位计：每天 money 按当日参考点位 L 折成 '指数单位' money/L，
      净申购 units += money/L、money_total += money；净赎回按均价减 units；
      成本线 = money_total / units_total（单位=指数点位），与参考点位序列同轴可比；
    - 筹码分布按参考点位分桶、以金额加权堆入，赎回等比削减。
    输出：{label, funds, series:[{date, level, avg_cost, units, money}], chips:[{level_low,level_high,money}],
          latest_level, latest_cost, total_money_yi}。
    """
    members = _bucket_codes(conn, start, end).get(label, [])
    codes = [c for c, _a in members]
    if not codes:
        return {"label": label, "funds": 0, "series": [], "chips": [], "latest_level": None,
                "latest_cost": None, "total_money_yi": 0.0}
    levels = _reference_levels(conn, label, codes, start, end)
    # 逐日合并金额
    placeholders = ",".join("?" for _ in codes)
    day_money: dict[str, float] = {}
    for day, amt in conn.execute(
        f"SELECT date, SUM(amt_yi) FROM {TABLE} WHERE code IN ({placeholders}) AND date BETWEEN ? AND ? GROUP BY date",
        [*codes, start, end],
    ):
        day_money[str(day)[:10]] = float(amt or 0.0)

    ordered = sorted(day_money)
    if not ordered:
        return {"label": label, "funds": len(codes), "series": [], "chips": [], "latest_level": None,
                "latest_cost": None, "total_money_yi": 0.0}
    present_levels = [levels[d] for d in ordered if d in levels]
    if not present_levels:
        return {"label": label, "funds": len(codes), "series": [], "chips": [], "latest_level": None,
                "latest_cost": None, "total_money_yi": 0.0}
    lo0, hi0 = min(present_levels), max(present_levels)
    width = (hi0 - lo0) / bins if hi0 > lo0 else 1e-6

    def bucket(level: float) -> int:
        return min(bins - 1, max(0, int((level - lo0) / width)))

    pos_money = 0.0  # 当前净投入金额（亿），恒 ≥0
    pos_units = 0.0  # 对应的指数单位（money/level 累加），恒 ≥0
    chips = [0.0] * bins
    series: list[dict[str, Any]] = []
    last_level: float | None = None
    for day in ordered:
        money = day_money[day]
        level = levels.get(day, last_level)
        if level is None or level <= 0:
            continue
        last_level = level
        if money > 0:
            pos_units += money / level
            pos_money += money
            chips[bucket(level)] += money
        elif money < 0:
            # 比例削减：赎回按当前持仓占比同步减 money 与 units，均价不变且恒非负，
            # 避免巨额赎回把窗口内累计仓位算成负数导致成本畸变。
            held = pos_money
            if held > 0:
                factor = max(0.0, 1.0 + money / held)  # money<0 → factor∈[0,1)
                pos_money *= factor
                pos_units *= factor
            else:
                pos_money = 0.0
                pos_units = 0.0
            chips_total = sum(chips)
            if chips_total > 0:
                cf = max(0.0, 1.0 + money / chips_total)
                chips = [x * cf for x in chips]
        avg_cost = pos_money / pos_units if pos_units > 1e-9 else level
        series.append({
            "date": day, "level": round(level, 3),
            "avg_cost": round(avg_cost, 3),
            "units": round(pos_units, 4), "money": round(money, 1),
        })
    chips_out = [
        {"level_low": round(lo0 + i * width, 2), "level_high": round(lo0 + (i + 1) * width, 2),
         "money": round(chips[i], 1)}
        for i in range(bins) if chips[i] > 1e-6
    ]
    last = series[-1] if series else {}
    return {
        "label": label, "funds": len(codes), "series": series, "chips": chips_out,
        "latest_level": last.get("level"), "latest_cost": last.get("avg_cost"),
        "total_money_yi": round(pos_money, 1),
    }


def flow_overview(conn: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
    """全宽基资金水位 + 各指数堆当前浮盈（金额加权综合浮盈）。

    - cum_money：区间内每日净申赎金额累加（国家队总弹药水位，亿元）；
    - buckets：主要指数堆的累计金额、当前点位、估算成本、浮盈%；
    - composite_pnl_pct：各堆浮盈按累计投入金额加权（正=整体浮盈→派发诱因，负=整体被套→护盘）。
    """
    rows = conn.execute(
        f"SELECT date, SUM(amt_yi) FROM {TABLE} WHERE date BETWEEN ? AND ? GROUP BY date ORDER BY date",
        (start, end),
    ).fetchall()
    cum = 0.0
    cum_series = []
    for day, amt in rows:
        cum += float(amt or 0.0)
        cum_series.append({"date": str(day)[:10], "cum_yi": round(cum, 1), "day_yi": round(float(amt or 0.0), 1)})

    buckets = _bucket_codes(conn, start, end)
    # 只保留累计金额绝对值靠前的堆，避免长尾噪声
    top = sorted(buckets.items(), key=lambda kv: abs(sum(a for _c, a in kv[1])), reverse=True)[:10]
    bucket_stats = []
    weight_sum = 0.0
    pnl_sum = 0.0
    for label, _members in top:
        res = cost_and_chips_by_index(conn, label, start, end)
        money = res["total_money_yi"]
        lvl, cost = res["latest_level"], res["latest_cost"]
        pnl = (lvl / cost - 1.0) if (lvl and cost) else None
        bucket_stats.append({
            "label": label, "funds": res["funds"], "net_amt_yi": round(money, 1),
            "latest_level": lvl, "latest_cost": cost, "pnl_pct": round(pnl * 100, 1) if pnl is not None else None,
        })
        if pnl is not None and money > 0:  # 只按已投入的正仓位加权
            weight_sum += money
            pnl_sum += money * pnl
    composite = (pnl_sum / weight_sum * 100) if weight_sum > 0 else None
    return {
        "cum_series": cum_series,
        "total_cum_yi": round(cum, 1),
        "buckets": bucket_stats,
        "composite_pnl_pct": round(composite, 1) if composite is not None else None,
    }


def meta(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute(f"SELECT MIN(date), MAX(date), COUNT(*) FROM {TABLE}").fetchone()
    return {"first_date": row[0], "latest_date": row[1], "rows": row[2] or 0}


class EtfFlowsService:
    """实现 `marketdata/api.py` 的 EtfFlowsReader / EtfFlowsWriter。

    进程内单例；全部方法薄委托到本模块既有函数（不复制计算逻辑）。
    读方法只读 `etf_flow_daily`；`refresh` 是该表唯一写入口，只应经
    `RefreshEtfFlows` 用例由 TaskRunner 串行提交。
    """

    def meta(self, conn: sqlite3.Connection) -> dict[str, Any]:
        """流量表覆盖元信息（首/末日期、行数）；只读。"""
        return meta(conn)

    def daily_series(self, conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
        """区间每日全市场净申赎序列；只读。"""
        return daily_series(conn, start, end)

    def day_detail(self, conn: sqlite3.Connection, day: str, limit: int = 8) -> dict[str, Any]:
        """单日 Top 增/减明细；只读。"""
        return day_detail(conn, day, limit=limit)

    def range_stats(
        self, conn: sqlite3.Connection, start: str, end: str, top_n: int = 20
    ) -> dict[str, Any]:
        """区间累计与 TOP 增/减统计；只读。"""
        return range_stats(conn, start, end, top_n=top_n)

    def cost_and_chips(
        self, conn: sqlite3.Connection, code: str, start: str, end: str
    ) -> dict[str, Any]:
        """单只宽基移动加权成本线 + 筹码分布；只读。"""
        return cost_and_chips(conn, code, start, end)

    def index_buckets(self, conn: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
        """区间内跟踪指数分桶（哪些指数有流量数据）；只读。"""
        return index_buckets(conn, start, end)

    def cost_and_chips_by_index(
        self, conn: sqlite3.Connection, label: str, start: str, end: str
    ) -> dict[str, Any]:
        """指数合并成本线 + 筹码分布；只读。"""
        return cost_and_chips_by_index(conn, label, start, end)

    def flow_overview(self, conn: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
        """区间流量总览（国家队动向汇总口径）；只读。"""
        return flow_overview(conn, start, end)

    def refresh(
        self,
        conn: sqlite3.Connection,
        full: bool = False,
        end: str | None = None,
        report: Any = None,
    ) -> dict[str, Any]:
        """重算 `etf_flow_daily`（唯一写入口）：full=全量重建，否则增量。"""
        return refresh(conn, full=full, end=end, report=report)
