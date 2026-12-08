"""实验专用(非生产): 抓取 MA250 跌破策略验证所需的全部行情数据到 /tmp/ma250。

独立于生产代码: 只读腾讯行情镜像, 不写 DB、不改配置、不重启服务。
腾讯源风控敏感: 多镜像轮换 + 限流(≥0.35s/请求) + 指数/ETF 分块拉取。

用法: cd backend && ../.venv/bin/python _tmp_ma250_fetch.py
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

OUT = Path("/tmp/ma250")
OUT.mkdir(parents=True, exist_ok=True)

MIRRORS = [
    "https://ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{start},{end},{limit},{fq}",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param={symbol},day,{start},{end},{limit},{fq}",
    "https://web.ifzq.gtimg.cn/appstock/app/newfqkline/get?param={symbol},day,{start},{end},{limit},{fq}",
]
CHUNK_NATURAL_DAYS = 850  # 每块自然日跨度(≈600 交易日, 单次上限约 640~700 根)
CHUNK_LIMIT = 650
SLEEP = 0.35

# (标签, 腾讯symbol, 复权口径列表, 起始日)  起始日按上市/发布日收紧, 少打空请求
TARGETS = [
    ("510720", "sh510720", ["qfq", "bfq", "hfq"], "2024-04-01"),  # 红利国企ETF国泰(2024-05-15上市)
    ("510880", "sh510880", ["qfq", "bfq", "hfq"], "2006-12-01"),  # 红利ETF华泰柏瑞(2007上市, 长历史可交易代理)
    ("000824", "sh000824", ["bfq"], "2005-01-01"),  # 上证国企红利指数(510720 跟踪标的)
    ("000015", "sh000015", ["bfq"], "2005-01-01"),  # 上证红利指数(510880 跟踪标的)
    ("000922", "sh000922", ["bfq"], "2008-01-01"),  # 中证红利指数
    ("512890", "sh512890", ["qfq", "bfq"], "2018-11-01"),  # 红利低波ETF(2018-12上市)
    ("515450", "sh515450", ["qfq", "bfq"], "2019-12-01"),  # 红利低波50ETF(2020-01上市)
    ("515080", "sh515080", ["qfq", "bfq"], "2019-10-01"),  # 中证红利ETF(2019-11上市)
    ("510300", "sh510300", ["qfq", "bfq"], "2012-04-01"),  # 沪深300ETF(非红利对照组)
    ("000300", "sh000300", ["bfq"], "2005-01-01"),  # 沪深300指数
    ("511880", "sh511880", ["qfq"], "2013-01-01"),  # 货币ETF(空仓期现金收益基准)
]


def _get(url: str) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"    [warn] {type(e).__name__}: {e}")
        return None


def _rows(symbol: str, data: dict | None, fq: str) -> list[list]:
    if not data:
        return []
    node = data.get("data", {}).get(symbol, {})
    # 严格键匹配: 禁止静默回退到 day 键(raw 冒充复权)
    key = {"qfq": "qfqday", "hfq": "hfqday", "bfq": "day"}.get(fq, "day")
    if fq == "bfq":
        return node.get("day") or node.get("qfqday") or []
    return node.get(key) or []


def fetch_range(symbol: str, fq: str, start: str, end: str) -> list[dict]:
    s = datetime.strptime(start, "%Y-%m-%d")
    e = datetime.strptime(end, "%Y-%m-%d")
    merged: list[list] = []
    mirror_i = 0
    while s <= e:
        we = min(s + timedelta(days=CHUNK_NATURAL_DAYS), e)
        ws = s.strftime("%Y-%m-%d")
        wes = we.strftime("%Y-%m-%d")
        rows: list[list] = []
        for attempt in range(len(MIRRORS) * 2):
            url = MIRRORS[mirror_i % len(MIRRORS)].format(
                symbol=symbol, start=ws, end=wes, limit=CHUNK_LIMIT, fq=fq
            )
            data = _get(url)
            if data is not None:
                rows = _rows(symbol, data, fq)
                # newfqkline 会多返回窗口前的行, 按日期窗口过滤
                rows = [r for r in rows if r and ws <= r[0] <= wes]
                if rows:
                    break
                # 请求成功但窗口无数据 = 上市前空窗口, 合法, 不再重试
                if data.get("code") == 0 and data.get("data"):
                    break
            mirror_i += 1
            time.sleep(0.6 * (attempt + 1))
        if not rows:
            print(f"    [info] {symbol} {fq} {ws}~{wes} 无数据(上市前或接口空)")
        merged.extend(rows)
        s = we + timedelta(days=1)
        time.sleep(SLEEP)
    seen: set[str] = set()
    out: list[dict] = []
    for r in sorted(merged, key=lambda x: x[0]):
        if len(r) < 6 or r[0] in seen:
            continue
        seen.add(r[0])
        out.append(
            {
                "date": r[0],
                "open": float(r[1]),
                "close": float(r[2]),
                "high": float(r[3]),
                "low": float(r[4]),
                "volume": float(r[5]),
            }
        )
    return out


def main() -> None:
    end = datetime.now().strftime("%Y-%m-%d")
    for tag, symbol, fqs, beg in TARGETS:
        for fq in fqs:
            fn = OUT / f"{tag}_{fq}.json"
            if fn.exists():
                rows = json.loads(fn.read_text())
                print(f"[skip] {tag} {fq}: 已缓存 {len(rows)} 根 {rows[0]['date']}~{rows[-1]['date']}")
                continue
            rows = fetch_range(symbol, fq, beg, end)
            fn.write_text(json.dumps(rows))
            if rows:
                print(
                    f"[ok]   {tag} {fq}: {len(rows)} 根 {rows[0]['date']}~{rows[-1]['date']} "
                    f"close {rows[0]['close']:.4f}->{rows[-1]['close']:.4f}"
                )
            else:
                print(f"[fail] {tag} {fq}: 空")


if __name__ == "__main__":
    main()
