from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request

from value import store
from value.config import KLINE_START_YEAR, MCAP_MIN_YI, REAL_ESTATE_KEYWORDS

FETCH_SLEEP_SEC = 0.4
_EM_UT = "fa5fd1943c7b386f172d6893dbfba10b"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RATIO_TOL = 0.004  # HFQ/RAW 复权比 ≥1 的舍入容差(仿射复权 F≥1, D≥0, 实测确认)


def _symbol(code: str) -> str:
    """腾讯行情代码前缀: 沪市 6/9/5(ETF) → sh, 其余(0/3/1) → sz。"""
    return ("sh" if code.startswith(("6", "9", "5")) else "sz") + code


def _try(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:  # 远端限流/断连: 记录并返回 None, 不崩任务
        print(f"[value-fetch] {getattr(fn, '__name__', fn)} failed: {e}")
        return None


def _https_json(url: str, params: dict, retries: int = 3, timeout: int = 20):
    """HTTPS GET → JSON(urllib 直连, 退避重试); 最终失败返回 None(不崩任务)。
    不用 requests: 东财部分节点对 requests TLS 指纹直接断连, urllib 稳定可达。"""
    full = url + "?" + urllib.parse.urlencode(params)
    host = urllib.parse.urlparse(url).netloc
    for i in range(retries):
        try:
            req = urllib.request.Request(full, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            if i == retries - 1:
                print(f"[value-fetch] {host} failed: {type(e).__name__} {e}")
            time.sleep(1.0 + i)
    return None


def _secid(code: str) -> str:
    """东财 secid: 6/9 开头为沪市(1.), 其余深市/北交所(0.)。"""
    return ("1." if code.startswith(("6", "9")) else "0.") + code


def fetch_universe(progress) -> list[str]:
    """候选宇宙: 市值≥300亿 + PE>0 + 非地产(当前快照预筛, 分页 pz=100)。"""
    pre: list[tuple[str, str, float]] = []
    pn = 1
    while True:
        d = _https_json(
            "https://push2delay.eastmoney.com/api/qt/clist/get",
            {
                "pn": pn,
                "pz": 100,
                "po": 1,
                "np": 1,
                "ut": "bd1d9ddb04089700cf9c27f6f7426281",
                "fltt": 2,
                "invt": 2,
                "fid": "f12",
                "fs": "m:0 t:6,m:0 t:80,m:1 t:2,m:1 t:23,m:0 t:81 s:2048",
                "fields": "f12,f14,f20,f9",
            },
        )
        data = (d or {}).get("data") or {}
        diff = data.get("diff") or []
        if not diff:
            break
        for r in diff:
            code = str(r.get("f12", ""))
            if code.startswith(("4", "8", "9")):  # 北交所/老三板: 腾讯源不覆盖且不符主板白马定位
                continue
            mcap, pe = r.get("f20"), r.get("f9")
            if not isinstance(mcap, (int, float)) or not isinstance(pe, (int, float)):
                continue
            if mcap / 1e8 >= MCAP_MIN_YI and pe > 0:
                pre.append((code, str(r.get("f14", "")), mcap / 1e8))
        total = data.get("total") or 0
        if pn * 100 >= total:
            break
        pn += 1
        if pn % 10 == 0:
            progress(0, 0, f"预筛扫描 {pn * 100}/{total}, 命中 {len(pre)}")
        time.sleep(0.15)
    progress(0, len(pre), f"预筛 {len(pre)} 只, 逐只取行业/股本")

    codes: list[str] = []
    for i, (code, name, _mcap) in enumerate(pre):
        industry, shares_yi = _fetch_info(code)
        if any(k in industry for k in REAL_ESTATE_KEYWORDS):
            continue
        store.upsert_stock_info(code, name, industry, shares_yi)
        codes.append(code)
        if i % 25 == 0:
            progress(i, len(pre), f"宇宙预筛 {i}/{len(pre)}")
        time.sleep(0.15)
    progress(len(pre), len(pre), f"候选宇宙 {len(codes)} 只")
    return codes


def _fetch_info(code: str) -> tuple[str, float | None]:
    """行业 + 总股本(亿股); 失败返回 ('', None)。"""
    d = _https_json(
        "https://push2delay.eastmoney.com/api/qt/stock/get",
        {"secid": _secid(code), "invt": 2, "fltt": 2, "fields": "f57,f58,f84,f127", "ut": _EM_UT},
    )
    data = (d or {}).get("data") or {}
    industry = str(data.get("f127") or "")
    shares_yi: float | None = None
    try:
        shares_yi = float(data.get("f84") or 0) / 1e8
    except (TypeError, ValueError):
        pass
    return industry, shares_yi


def _norm_date(v) -> str:
    """任意输入 → 'YYYY-MM-DD' 或 ''。
    对抗性: pd.NaT 拥有 .date 属性(旧代码 str(NaT.date()) 落库 "NaT" 脏字符串的根因),
    故不再信任属性探测结果, 统一用正则终判; NaT/None/乱串一律归一为 ""。"""
    if v is None:
        return ""
    date_fn = getattr(v, "date", None)
    if callable(date_fn):
        try:
            s = str(date_fn())
        except (ValueError, TypeError):
            return ""
        return s if _DATE_RE.match(s) else ""
    s = str(v).strip()[:10]
    return s if _DATE_RE.match(s) else ""


def _parse_dividend_df(df) -> list[dict]:
    """东财分红明细 → 每笔独立行 [{fiscal_year,dps,split_factor,announce_date,ex_date}]。
    同财年多笔(中期+年报)不在存储层聚合 — 聚合是引擎职责(check_gates 按财年求和),
    存储层保留每笔事实(各自除权日/公告日), 旧版按财年归并会丢失后续笔的除权日。
    split_factor = 1+送转总比例/10(10送3→1.3): 送转与现金可同行共存, 纯送转行 dps=0;
    未执行行(除权日空)仍入表(预案公告日供安检门 as-of 判定), 复权重建只认有除权日的行;
    无现金无送转行拒收。"""
    out: list[dict] = []
    for _, r in df.iterrows():
        fy_raw = str(r.get("报告期", ""))[:4]
        if not fy_raw.isdigit():
            continue
        ex = _norm_date(r.get("除权除息日"))
        dps = 0.0
        ratio = r.get("现金分红-现金分红比例")
        try:
            dps = float(ratio) / 10.0
        except (TypeError, ValueError):
            dps = 0.0
        if math.isnan(dps) or not 0 <= dps < 1e4:  # NaN/负值/荒谬值一律拒收
            dps = 0.0
        split = 1.0
        try:
            split = 1.0 + float(r.get("送转股份-送转总比例")) / 10.0
        except (TypeError, ValueError):
            split = 1.0
        if math.isnan(split) or not 0.5 <= split <= 3.0:  # 送转因子合理带(10送10=2.0 封顶有余)
            split = 1.0
        if dps <= 0 and abs(split - 1.0) < 1e-9:
            continue  # 无现金无送转: 非复权事件
        out.append(
            {
                "fiscal_year": int(fy_raw),
                "dps": round(dps, 6),
                "split_factor": round(split, 6),
                "announce_date": _norm_date(r.get("预案公告日")),
                "ex_date": ex,
            }
        )
    return sorted(out, key=lambda x: (x["fiscal_year"], x["ex_date"], x["announce_date"]))


def _fetch_dividends(code: str) -> list[dict] | None:
    """拉取分红; 上游失败返回 None(区别于"确无分红"的 [], 防止失败时清空存量)。"""
    import akshare as ak

    df = _try(ak.stock_fhps_detail_em, symbol=code)
    if df is None:
        return None
    if df.empty:
        return []
    return _parse_dividend_df(df)


def _fetch_roes(code: str) -> list[dict] | None:
    """年度 ROE; 上游失败返回 None(防清空存量)。披露日缺失用法定截止日 FY+1-04-30(文档化近似)。"""
    import akshare as ak

    df = _try(ak.stock_financial_analysis_indicator, symbol=code, start_year="2005")
    if df is None:
        return None
    if df.empty:
        return []
    out = []
    for _, r in df.iterrows():
        d = str(r.get("日期", ""))
        if not d.endswith("12-31"):
            continue  # 仅年度 ROE
        roe = r.get("净资产收益率(%)")
        if roe is None:
            continue
        try:
            roe_v = float(roe)
        except (TypeError, ValueError):
            continue
        if not -100 <= roe_v <= 100:  # 值域守卫: 脏数据拒收
            continue
        fy = int(d[:4])
        out.append({"fiscal_year": fy, "roe": roe_v, "disclose_date": f"{fy + 1}-04-30"})
    return sorted(out, key=lambda x: x["fiscal_year"])


def _fetch_pe(code: str) -> list[tuple[str, float]] | None:
    """PE-TTM 日线(东财估值明细, 分页降序全量); 任一页失败返回 None(残缺序列会静默覆盖存量, 故整只放弃)。"""
    out: list[tuple[str, float]] = []
    pn = 1
    while True:
        d = _https_json(
            "https://datacenter.eastmoney.com/securities/api/data/v1/get",
            {
                "reportName": "RPT_VALUEANALYSIS_DET",
                "columns": "TRADE_DATE,PE_TTM",
                "filter": f"(SECURITY_CODE=\"{code}\")(TRADE_DATE>='{KLINE_START_YEAR}-01-01')",
                "pageNumber": pn,
                "pageSize": 500,
                "sortColumns": "TRADE_DATE",
                "sortTypes": -1,
                "source": "SECURITIES",
                "client": "PC",
            },
        )
        if d is None:
            return None
        result = (d or {}).get("result") or {}
        rows = result.get("data") or []
        for r in rows:
            pe = r.get("PE_TTM")
            if pe is None:
                continue
            try:
                pe_v = float(pe)
                dt = str(r["TRADE_DATE"])[:10]
            except (TypeError, ValueError, KeyError):
                continue
            if _DATE_RE.match(dt) and -1e6 < pe_v < 1e6:  # 日期/值域净化
                out.append((dt, pe_v))
        if not rows or pn >= (result.get("pages") or 0):
            break
        pn += 1
        time.sleep(FETCH_SLEEP_SEC)
    return out
