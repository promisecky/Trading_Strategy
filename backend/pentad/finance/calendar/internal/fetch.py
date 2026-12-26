"""A 股交易日历源(akshare/新浪)。"""

from __future__ import annotations

_CACHE: list[str] | None = None


def fetch_trade_dates(force: bool = False) -> list[str]:
    """全部 A 股交易日(YYYY-MM-DD 升序), 失败返回空列表。"""
    global _CACHE
    if force:
        _CACHE = None
    if _CACHE is not None:
        return _CACHE
    try:
        import akshare as ak

        # akshare 1.20.45 把接口从 tool_trade_date_hist_sina 改名为
        # calendar_trade_date_hist_sina；本地旧版仍用旧名，二者都兼容。
        fn = getattr(ak, "calendar_trade_date_hist_sina", None) or getattr(ak, "tool_trade_date_hist_sina", None)
        if fn is None:
            print("[FETCH] trade calendar failed: akshare 交易日历接口不存在")
            return []
        df = fn()
        if df is None or df.empty or "trade_date" not in df.columns:
            return []
        dates = sorted({str(d)[:10] for d in df["trade_date"]})
        _CACHE = dates
        print(f"[FETCH] trade calendar loaded: {len(dates)} days")
        return dates
    except Exception as e:
        print(f"[FETCH] trade calendar failed: {e}")
        return []
