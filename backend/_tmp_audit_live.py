import json
import urllib.request


def compare_live(metrics: dict, res: dict, lag_set: set[str], inp: dict) -> None:
    # 5e 落后个股对回测/持仓的影响
    lag_in_universe = sorted(lag_set & set(inp["codes"]))
    print(f"   5e 落后个股仍在回测宇宙: {lag_in_universe}")
    print(f"   末日持仓: { {c: round(p['cash_in'], 3) for c, p in res['final']['positions'].items()} }")
    print(f"   末日持仓∩落后: {sorted(set(res['final']['positions']) & lag_set)}")
    print(f"   blocked(涨跌停/停牌拒单) {len(res['blocked'])} 笔")

    # ================= 6. 与在线接口对比 =================
    print("=" * 70)
    print("6. 在线接口 /api/value/backtest 对比")
    try:
        with urllib.request.urlopen("http://127.0.0.1:8001/api/value/backtest?start=2018-01-01", timeout=120) as r:
            live = json.load(r)
        lm = live.get("metrics") or {}
        print(
            f"   在线 metrics: 年化{lm.get('annual_return_pct')}% 夏普{lm.get('sharpe')} 回撤{lm.get('max_drawdown_pct')}% "
            f"胜率{lm.get('win_rate_pct')}% round={lm.get('round_count')} | 末日期={live.get('last_date') or (live.get('history') or [{}])[-1].get('date')}"
        )
        same = all(
            abs(lm.get(k, 0) - metrics[k]) < 0.011
            for k in ("annual_return_pct", "sharpe", "max_drawdown_pct", "win_rate_pct")
        )
        print(f"   在线 vs 本次重跑一致: {same}")
    except Exception as e:
        print(f"   在线接口对比失败: {type(e).__name__} {e}")
