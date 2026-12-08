"""指数月频 PB 抓取(乐咕乐股)与存储。

来源与口径:
  - akshare.stock_index_pb_lg(乐咕乐股 index-basic-pb) 返回**月频**指数市净率,
    沪深300 自 2005-04 起 260 个月、中证500 自 2007-01 起 239 个月(含当月最新值);
  - 只取"市净率"列(权重法 PB), 同时保留指数收盘用于"PB 分位 vs 未来收益"检验;
  - 当月那一行是**未完成月**, 引擎在展开日频状态时只用上月及更早(次月生效), 不构成前视;
  - 交叉核对: 蛋卷基金当前 PB(沪深300 1.3386 / 2026-11) 与本表末日值 1.32 吻合(<2%)。

失败处理: 抓取失败返回 0 且不清空存量(月频数据允许短期陈旧, 页面会显示 PB 截至日)。
"""

from __future__ import annotations

import math
from datetime import datetime

from quad import store

# 标的名 → (指数代码, 乐咕 symbol)
PB_SOURCES: list[tuple[str, str]] = [("000300", "沪深300"), ("000905", "中证500")]


def _load_one(code: str, symbol: str) -> list[tuple[str, float | None, float | None]]:
    import akshare as ak  # 延迟导入: akshare 首次 import 约 3~5 秒, 不拖慢服务启动

    df = ak.stock_index_pb_lg(symbol=symbol)
    rows: list[tuple[str, float | None, float | None]] = []
    for _, r in df.iterrows():
        d = str(r["日期"])
        pb = r["市净率"]
        idx = r["指数"]
        # NaN(空值) → 不写入, 保留库中脏值不覆盖的语义交给 COALESCE
        pb_v = float(pb) if isinstance(pb, (int, float)) and not math.isnan(pb) else None
        idx_v = float(idx) if isinstance(idx, (int, float)) and not math.isnan(idx) else None
        rows.append((d, pb_v, idx_v))
    return rows


def fetch_pb_monthly() -> int:
    """刷新两只宽基指数的月频 PB; 返回写入行数(单源失败不影响另一只)。"""
    total = 0
    for code, symbol in PB_SOURCES:
        try:
            rows = _load_one(code, symbol)
        except Exception as e:
            print(f"[quad-pb] {code} {symbol} 抓取失败: {type(e).__name__} {e}")
            continue
        total += store.upsert_valuation(code, rows)
    if total:
        store.set_meta("pb_updated_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return total


def pb_status() -> dict:
    """页面用: 每个指数的 PB 覆盖区间、最新值、最新分位(截至末日, 仅供展示)。"""
    out: dict = {}
    for code, _symbol in PB_SOURCES:
        rows = store.get_valuation(code)
        if not rows:
            out[code] = {"rows": 0}
            continue
        vals = [r["pb"] for r in rows]
        last = rows[-1]
        pct_now = sum(1 for v in vals if v <= last["pb"]) / len(vals)
        out[code] = {
            "rows": len(rows),
            "first": rows[0]["date"],
            "last": last["date"],
            "pb": round(last["pb"], 4),
            "pct_now": round(pct_now, 4),
            "updated": store.get_meta("pb_updated_at"),
        }
    return out


def pb_for_instrument(inst: dict) -> list[dict]:
    """标的对应的 PB 序列(趋势型标的返回空, 引擎据此完全忽略估值维度)。"""
    code = inst.get("index_code")
    if inst["kind"] != "valuation" or code not in {c for c, _ in PB_SOURCES}:
        return []
    return store.get_valuation(code)


__all__ = ["PB_SOURCES", "fetch_pb_monthly", "pb_for_instrument", "pb_status"]
