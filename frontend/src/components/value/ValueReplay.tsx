import type { ValueWorkspace } from './useValueWorkspace'
import { RULE_LABEL } from './rules'
import StatCard from './ValueStatCard'
import ValueEquityChart from './ValueEquityChart'

export default function ValueReplay(workspace: ValueWorkspace) {
  const { tab, range, btStart, backtest, ov, equityByDate, showKline, sellByCode } = workspace
  if (!ov?.ready) return null
  const positions = Object.entries(ov.positions ?? {})
  return (
    <>
      {/* ---------------- 栏二: 组合回测(对标 ETF 组合回测) ---------------- */}
      {tab === 'backtest' && (
        backtest.isLoading ? (
          <div className="text-gray-500 text-center py-16">回测计算中(首次约 30 秒)...</div>
        ) : backtest.data ? (
          <div className="space-y-4">
            <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-5 gap-3">
              <StatCard label="累计收益" value={`${backtest.data.metrics.total_return_pct > 0 ? '+' : ''}${backtest.data.metrics.total_return_pct}%`}
                tone={backtest.data.metrics.total_return_pct >= 0 ? 'green' : 'red'} sub={`${backtest.data.start} 起`} />
              <StatCard label="年化收益" value={`${backtest.data.metrics.annual_return_pct}%`}
                tone={backtest.data.metrics.annual_return_pct >= 0 ? 'green' : 'red'} />
              <StatCard label="最大回撤" value={`${backtest.data.metrics.max_drawdown_pct}%`} tone="red"
                sub={`夏普 ${backtest.data.metrics.sharpe} · 卡玛 ${backtest.data.metrics.calmar}`} />
              <StatCard label="胜率" value={`${backtest.data.metrics.win_rate_pct}%`}
                sub={`${backtest.data.metrics.round_count} 次往返`} />
              <StatCard label="资金利用率" value={`${backtest.data.metrics.utilization_pct}%`}
                sub={`${backtest.data.metrics.trade_count} 笔 · 年均 ${backtest.data.metrics.trades_per_year}`} />
            </div>

            <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
              <div className="text-xs text-gray-500 mb-2">
                净值曲线({btStart} → {range.end ?? '最新'}) + 买卖点(▲绿买 ▼红卖, 点击三角看明细) ·{' '}
                {backtest.data.idle_fund?.mode === 'fund'
                  ? `闲钱 = ${backtest.data.idle_fund.name}(${backtest.data.idle_fund.code}) 实际日线收益, 缺失日按年化 ${backtest.data.idle_yield_pct}% 兜底`
                  : `闲钱年化 ${backtest.data.idle_yield_pct}%`}
                {' '}· 次日开盘成交 · 无前视
              </div>
              <ValueEquityChart history={backtest.data.history} trades={backtest.data.trades} />
            </div>

            {positions.length > 0 && (
              <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                <div className="text-xs text-gray-500 mb-2">当前持仓 ({positions.length}/{ov.max_slots})</div>
                <div className="flex flex-wrap gap-2">
                  {positions.map(([code, p]) => {
                    const inPool = (ov.pool ?? []).some(pp => pp.code === code)
                    return (
                      <span key={code} className="px-2 py-1 rounded text-xs bg-gray-800 text-gray-300 border border-gray-700 cursor-pointer hover:border-gray-500"
                        onClick={() => showKline(code)}>
                        {code} {p.name ?? ''}
                        <span className="text-gray-500 ml-1">成本 {p.cost.toFixed(2)}</span>
                        {p.price != null && <span className="text-gray-500 ml-1">现 {p.price.toFixed(2)}</span>}
                        {p.pnl_pct != null && (
                          <span className={`ml-1 font-mono ${p.pnl_pct >= 0 ? 'text-red-400' : 'text-green-400'}`}>
                            {p.pnl_pct >= 0 ? '+' : ''}{p.pnl_pct}%
                          </span>
                        )}
                        {p.weight_pct != null && <span className="text-sky-400 ml-1">仓位 {p.weight_pct}%</span>}
                        <span className="text-gray-600 ml-1">@{p.buy_date} 起</span>
                        {sellByCode.has(code) && (
                          <span className="ml-1 px-1 py-0.5 rounded bg-amber-500/25 text-amber-300 font-semibold">
                            次日开盘卖出
                          </span>
                        )}
                        {!inPool && (
                          <span className="text-amber-400 ml-1" title="季度重建后已不在新池: 不强制卖, 继续按①动态止损/②移动止盈/③bias≥1.08 三规则持有; 卖出后不再买回">
                            出池·持有至卖出规则
                          </span>
                        )}
                      </span>
                    )
                  })}
                </div>
              </div>
            )}

            <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
              <div className="flex items-center justify-between mb-2">
                <div className="text-xs text-gray-500">交易记录留存（共 {backtest.data.trades.length} 条）</div>
                <div className="text-[11px] text-gray-600" title="回测以期初净值=1 归一化: 单票金额=信号日总资产÷5, 故仓位占比恒≈20%; 实际下单按自有等比例放大即可">
                  归一化回测(期初=1): 单票=信号日总资产÷5 · 仓位占比≈20%/笔
                </div>
              </div>
              <div className="overflow-x-auto max-h-[480px] overflow-y-auto">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-gray-900">
                    <tr className="text-gray-500 border-b border-gray-800">
                      <th className="text-left py-1.5 pr-3">成交日</th>
                      <th className="text-left py-1.5 pr-3">信号日</th>
                      <th className="text-left py-1.5 pr-3">标的</th>
                      <th className="text-left py-1.5 pr-3">操作</th>
                      <th className="text-right py-1.5 pr-3">价格</th>
                      <th className="text-right py-1.5 pr-3">仓位占比</th>
                      <th className="text-right py-1.5 pr-3">盈亏%</th>
                      <th className="text-left py-1.5">理由</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...backtest.data.trades].reverse().map((t, i) => {
                      const eq = equityByDate.get(t.date)
                      const weight = eq ? ((t.amount / eq) * 100).toFixed(1) : '-'
                      return (
                        <tr key={i} className="border-b border-gray-800/50 hover:bg-gray-800/30">
                          <td className="py-1.5 pr-3 text-gray-400 font-mono">{t.exec_date}</td>
                          <td className="py-1.5 pr-3 text-gray-600 font-mono">{t.date}</td>
                          <td className="py-1.5 pr-3 text-gray-300">
                            <button className="hover:text-sky-400" onClick={() => showKline(t.code)}>
                              {t.code} {t.name ?? ''}
                            </button>
                          </td>
                          <td className={`py-1.5 pr-3 ${t.action === 'BUY' ? 'text-green-400' : 'text-red-400'}`}>
                            {t.action === 'BUY' ? (t.kind === 'side' ? '买·侧门' : '买·主信号') : `卖·${RULE_LABEL[t.rule ?? 0] ?? t.rule}`}
                          </td>
                          <td className="py-1.5 pr-3 text-right text-gray-400 font-mono">{t.price.toFixed(2)}</td>
                          <td className="py-1.5 pr-3 text-right text-gray-400 font-mono">{weight}%</td>
                          <td className={`py-1.5 pr-3 text-right font-mono ${t.pnl_pct != null ? (t.pnl_pct >= 0 ? 'text-red-400' : 'text-green-400') : 'text-gray-600'}`}>
                            {t.pnl_pct != null ? `${t.pnl_pct > 0 ? '+' : ''}${t.pnl_pct}` : '-'}
                          </td>
                          <td className="py-1.5 text-gray-500">{t.reason}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        ) : (
          <div className="text-red-400 text-center py-16">回测数据加载失败</div>
        )
      )}

    </>
  )
}
