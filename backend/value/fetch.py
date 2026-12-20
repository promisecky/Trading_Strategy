"""价值回归数据抓取层 — 直连可用 HTTPS 源, 限流/重试/断点续传(已缓存跳过)。

本机出口封锁 HTTP 明文与百度/乐咕, 实测可达源(2026-08):
- 宇宙预筛: push2delay.eastmoney.com clist(延迟行情, 收盘确认策略无影响)
- 行业/总股本: push2delay stock/get
- K线: 腾讯 ifzq.gtimg.cn(HTTPS, 单次≤~640根故按 850 自然日分块) RAW 必拉;
  复权价不再存腾讯 hfq — 2026-11-21 对抗性审计实证其为仿射复权 hfq=F·raw+D
  (分红持现口径, 非除权日收益=raw×k, k<1), 直接作收益空间系统性压缩回撤/夏普;
  改存 adjust.rebuild_tr_rows 重建的乘除红利再投资 TR(RAW+分红表, 锚点首存行),
  腾讯 hfq 降为可选交叉验证源(反推配股等表外事件) — 科创板镜像缺 hfqday 键
  不再阻塞日更(旧死循环: hfq 失败→fail-closed→个股永久停更)。
  例外: 闲钱基金 511880 仍存腾讯 hfq(计息用收盘比, 仿射压缩方向保守且量级次要)。
- PE-TTM 日线: datacenter.eastmoney.com RPT_VALUEANALYSIS_DET
- 分红/送转: akshare stock_fhps_detail_em(datacenter-web, HTTPS 可达), 每笔独立存行
- ROE: akshare stock_financial_analysis_indicator(新浪, HTTPS 可达)

净化层(fail-closed): 日期/值域校验, 脏行拒收; RAW 缺窗/真失败整只拒收;
抓取失败绝不清空存量。TR 重建 fail-open: hfq 缺失时仅表内事件重建(表为主源)。

近似项(文档化):
- 宇宙预筛用当前快照(市值/行业), 历史季度池仍以 as-of 基本面门判定(幸存者偏差无法离线消除, 结论中声明);
- ROE 披露日缺失时用法定截止日(年报 FY+1-04-30);
- 增量窗口内的表外事件(配股)待下次全量重建自愈; 除权日在分红表入库前掠过时
  由 hfq 交叉验证触发该股分红刷新+全量重建自愈(hfq 不可用时待全量任务)。
"""

from __future__ import annotations

import time
from datetime import datetime

from value import cache, store
from value.config import IDLE_FUND_CODE, KLINE_START_YEAR, POOL_MONTHS
from value.engine import build_pool
from value.fundamentals import (
    _DATE_RE,
    FETCH_SLEEP_SEC,
    _fetch_dividends,
    _fetch_roes,
    _norm_date,
    _parse_dividend_df,
    _symbol,
    fetch_universe,
)
from value.incremental import _fetch_pe_since, _incremental_dual, _incremental_tr, _rebuild_tr_local, fetch_stock
from value.quotes import _fetch_kline_pair, _fetch_kline_tr, _kline_rows, _merge_pair, _tencent_kline


def job_value_fetch(progress) -> dict:
    """抓取候选宇宙 + 逐只基本面/K线。
    断点续传: 无数据或最新K线日落后于宇宙最新日才重拉(每日增量更新靠此)。"""
    info_codes = _existing_codes()
    if not info_codes:
        info_codes = fetch_universe(progress)
    from base.store.calendar_repo import get_trade_days

    days = get_trade_days(end=datetime.now().strftime("%Y-%m-%d"))
    target = days[-1] if days else (max(store.latest_kline_dates().values()) if store.latest_kline_dates() else "")
    latest = store.latest_kline_dates()
    todo = [c for c in info_codes if latest.get(c, "") < target]
    done = 0
    failed = 0
    for i, code in enumerate(todo):
        try:
            n = fetch_stock(code)
        except Exception as e:  # 单只异常不中断整个任务(断点续传下次重试)
            failed += 1
            print(f"[value-fetch] {code} 抓取异常: {type(e).__name__} {e}")
            continue
        if not n["kline"]:  # 拉取/校验失败(存量未被触碰) → 计入失败, 下次重试
            failed += 1
            continue
        done += 1
        progress(i + 1, len(todo), f"{code} K线{n['kline']}(RAW+HFQ) 分红{n['dividends']} ROE{n['roes']} PE{n['pe']}")
        time.sleep(FETCH_SLEEP_SEC)
    _update_idle_fund()
    cache.invalidate_all()  # 数据已变: 失效回测/池缓存并后台重算, 前端下个请求即命中新数据
    return {"universe": len(info_codes), "fetched": done, "failed": failed, "skipped": len(info_codes) - len(todo)}


def job_value_upgrade_kline(progress) -> dict:
    """RAW+HFQ 双价迁移(幂等, 可断点续传): 缺 HFQ 价或缺 high/low 的存量个股
    全量重拉双价K线 + 每笔分红(NaT 修复), 旧 qfq 单价口径由此根除。
    ROE/PE 存量保留不重拉(与价格口径无关, 控制请求量)。"""
    todo = sorted(set(store.codes_missing_adj()) | set(store.codes_missing_hl()))
    done = 0
    failed = 0
    for i, code in enumerate(todo):
        try:
            n = fetch_stock(code, with_fundamentals=False)
            if n["kline"]:
                done += 1
                progress(i + 1, len(todo), f"{code} K线{n['kline']}根(RAW+HFQ) 分红{n['dividends']}笔")
            else:
                failed += 1
                progress(i + 1, len(todo), f"{code} 拉取/校验失败, 下次重试")
        except Exception as e:
            failed += 1
            print(f"[value-fetch] {code} 双价迁移异常: {type(e).__name__} {e}")
        time.sleep(FETCH_SLEEP_SEC)
    cache.invalidate_all()
    return {"todo": len(todo), "upgraded": done, "failed": failed}


def task_value_daily_update() -> dict:
    """定时任务(收盘后): 个股数据每日轻量增量更新(仅最新K线窗+PE增量)。"""
    return job_value_daily_fetch(lambda c, t, m: print(f"[value-daily] {c}/{t} {m}"))


def job_value_daily_fetch(progress) -> dict:
    """日更轻量路径: 每只仅拉最新K线窗(自该股最新日起) + PE增量首页,
    不拉分红/ROE(仅季报披露期变化, 由全量任务覆盖)。约 2 请求/只, 618 只≈10分钟。
    完成后重建池预览, 保证卡片指标与最新数据同步。"""
    latest = store.latest_kline_dates()
    universe_latest = max(latest.values()) if latest else ""
    info_codes = _existing_codes()
    if not info_codes:
        info_codes = fetch_universe(progress)
        latest = store.latest_kline_dates()
        universe_latest = max(latest.values()) if latest else ""
    # 目标日 = 日历上≤今天的最近交易日(全宇宙落后于它才需更新, 而非互相比较)
    from base.store.calendar_repo import get_trade_days

    days = get_trade_days(end=datetime.now().strftime("%Y-%m-%d"))
    target = days[-1] if days else universe_latest
    # 双价迁移门禁: 未完成 RAW+HFQ 迁移的个股不入日更清单(否则 qfq 旧行上追加 raw 新行
    # 会在衔接处造出假除权断层), 由 value_upgrade_kline 迁移任务统一处理
    unmigrated = set(store.codes_missing_adj())
    todo = [c for c in info_codes if latest.get(c, "") < target and c not in unmigrated]
    today = datetime.now().strftime("%Y-%m-%d")
    done = 0
    failed = 0
    for i, code in enumerate(todo):
        n_kl = 0
        try:
            since = latest.get(code, "")
            last = store.last_price_row(code) if since else None
            if not since or last is None or last[2] is None:
                # 新股无历史, 或存量尚未双价迁移(aclose 缺失) → 全量(含不变量校验)
                n = fetch_stock(code, with_fundamentals=not since)
                n_kl = n["kline"]
            else:
                n_kl, need_refresh = _incremental_tr(code, since, today, last)
                if need_refresh:  # 除权日掠过分红表: 刷新分红+本地全量重建自愈
                    divs2 = _fetch_dividends(code)
                    if divs2 is not None:
                        store.replace_dividends(code, divs2)
                        n_kl = _rebuild_tr_local(code, divs2)
                        print(f"[value-daily] {code} 分红刷新+TR 重建自愈 {n_kl} 行")
            pe_since = store.pe_max_date(code) or f"{KLINE_START_YEAR}-01-01"
            new_pe = _fetch_pe_since(code, pe_since)
            if new_pe:
                store.upsert_pe(code, new_pe)
            done += 1
            progress(i + 1, len(todo), f"{code} +{n_kl}K(RAW+HFQ) +{len(new_pe)}PE")
        except Exception as e:
            failed += 1
            print(f"[value-daily] {code} 更新异常: {type(e).__name__} {e}")
        time.sleep(FETCH_SLEEP_SEC)
    _update_idle_fund()
    cache.invalidate_all()
    job_value_rebuild_pool(lambda c, t, m: None)  # 池预览随数据同步刷新
    return {"todo": len(todo), "updated": done, "failed": failed}


def task_value_freshness_guard() -> dict:
    """小时级巡检(共享 ETF 交易日历): 任一个股落后于日历最近交易日即追更(含部分落后),
    新鲜时零开销直接返回 — 彻底兼容 调度错过/停机/网络抽风 等场景。
    双价迁移优先: 存在未迁移个股时, 日期即使新鲜也自动启动迁移任务(exclusive,
    已在运行则静默跳过), 杜绝旧口径数据上继续叠加新行。"""
    from base.store.calendar_repo import get_trade_days

    latest = store.latest_kline_dates()
    cur = max(latest.values()) if latest else ""
    unmigrated = store.codes_missing_adj()
    if unmigrated:
        from base.scheduler.job_manager import job_manager
        from base.scheduler.job_registry import JOB_DEFS, JOB_FNS

        if not job_manager.can_start("value_upgrade_kline", JOB_DEFS["value_upgrade_kline"]["exclusive"]):
            return {"fresh": False, "migrating": len(unmigrated), "job_id": None}  # 迁移已在运行
        # 巡检自身跑在工作线程(无事件循环): 同步执行迁移, 进度接入 job_manager 供前端展示;
        # exclusive 标记保证小时级重入被 can_start 拦住
        job_id = job_manager.submit("value_upgrade_kline", {}, True)
        job_manager.mark_running(job_id)
        try:
            result = JOB_FNS["value_upgrade_kline"](lambda c, t, m: job_manager.progress(job_id, c, t, m))
            job_manager.finish(job_id, result, None)
        except Exception as e:
            job_manager.finish(job_id, None, f"{type(e).__name__}: {e}")
        return {"fresh": False, "migrating": len(unmigrated), "job_id": job_id}
    days = get_trade_days(end=datetime.now().strftime("%Y-%m-%d"))
    target = days[-1] if days else cur
    info_codes = _existing_codes()
    lagging = [c for c in info_codes if latest.get(c, "") < target]
    if lagging:
        print(f"[value-guard] stale: max={cur} target={target} lagging={len(lagging)}, catching up...")
        res = task_value_daily_update()
        return {"fresh": False, **res}
    return {"fresh": True, "latest": cur}


def _update_idle_fund() -> int:
    """闲钱货币基金(511880)K线同步: 无历史/未双价迁移全量, 否则双价增量(守卫同上)。
    回测计息用 HFQ 收盘比(基金分红除权日 RAW 价跳降, HFQ 才是真实收益口径)。"""
    code = IDLE_FUND_CODE
    since = store.latest_kline_dates().get(code, "")
    today = datetime.now().strftime("%Y-%m-%d")
    last = store.last_price_row(code) if since else None
    if not since or last is None or last[2] is None:
        rows = _fetch_kline_pair(code)
        return store.replace_kline(code, rows) if rows else 0
    return _incremental_dual(code, since, today, last)


def task_value_quarterly_rebuild() -> dict:
    """定时任务(每日检查): 仅当最新K线日=季度月(1/4/7/10)首个交易日时才重建池,
    其余交易日直接跳过(幂等无副作用)。"""
    latest_dates = store.latest_kline_dates()
    latest = max(latest_dates.values()) if latest_dates else ""
    if not latest:
        return {"skipped": True, "reason": "无K线数据"}
    month = int(latest[5:7])
    if month not in POOL_MONTHS:
        return {"skipped": True, "reason": f"{latest} 非季度月"}
    from base.store.calendar_repo import get_trade_days

    month_days = get_trade_days(f"{latest[:7]}-01", latest)
    if not month_days or month_days[0] != latest:
        return {"skipped": True, "reason": f"{latest} 非 {month} 月首个交易日"}
    return job_value_rebuild_pool(lambda c, t, m: print(f"[value-rebuild] {c}/{t} {m}"))


def _existing_codes() -> list[str]:
    from base.store.database import get_connection

    conn = get_connection()
    try:
        return [r["code"] for r in conn.execute("SELECT code FROM value_stock_info ORDER BY code")]
    finally:
        conn.close()


def _pe_at(pe_map: dict[str, float], date: str):
    v = pe_map.get(date)
    if v is not None:
        return v
    prev = [k for k in pe_map if k <= date]
    return pe_map[max(prev)] if prev else None


def job_value_rebuild_pool(progress) -> dict:
    """以最新K线日为 as-of 重建季度池并落库(防前视: 仅用生效日≤as_of 数据)。"""
    counts = store.kline_row_counts()
    codes = [c for c in counts if counts[c] > 0]
    if not codes:
        progress(1, 1, "无K线数据, 先运行 value_fetch_data")
        return {"codes": 0, "pool": 0}
    kline = {c: store.get_kline(c) for c in codes}
    as_of = max(max(kl) for kl in kline.values())
    snaps = []
    for c in codes:
        snap = store.get_snapshot(c)
        if not snap or as_of not in kline[c]:
            continue
        price = kline[c][as_of]["close"]
        snap["price"] = price
        snap["mcap_yi"] = price * (snap.get("total_shares_yi") or 0)
        snap["pe_ttm"] = _pe_at(store.get_pe(c), as_of)
        snaps.append(snap)
    pool = build_pool(snaps, as_of)
    store.save_pool(as_of, pool)
    cache.invalidate_all()
    progress(1, 1, f"as_of {as_of}: 池 {len(pool)} 只")
    return {"codes": len(snaps), "pool": len(pool), "as_of": as_of}


__all__ = [
    "FETCH_SLEEP_SEC",
    "_DATE_RE",
    "_fetch_kline_tr",
    "_fetch_roes",
    "_kline_rows",
    "_merge_pair",
    "_norm_date",
    "_parse_dividend_df",
    "_symbol",
    "_tencent_kline",
    "fetch_stock",
    "fetch_universe",
    "job_value_daily_fetch",
    "job_value_fetch",
    "job_value_rebuild_pool",
    "job_value_upgrade_kline",
    "task_value_daily_update",
    "task_value_freshness_guard",
    "task_value_quarterly_rebuild",
]
