import type { GridWorkspace } from './useGridWorkspace'
import { Badge, Stat } from './GridDetails'
import { fmtMoney, fmtPct } from './display'

export default function GridReplay(workspace: GridWorkspace) {
  const { form, computedCfg, plan, fmtPrice, metrics } = workspace
  if (!plan) return null
  return (
    <>
      {/* 稳健筛选 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-4 space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm text-white font-medium">分段历史验证</span>
          {plan.robust?.status === 'pass' ? <Badge tone="green">全部通过</Badge> : <Badge tone="amber">未通过 / 未执行</Badge>}
          <span className="text-xs text-gray-500">{plan.robust?.reason}</span>
        </div>
        {!!plan.robust?.candidates?.length && (
          <div className="overflow-x-auto">
            <div className="text-xs text-gray-500 mb-1">前 25% 估线 → 次 25% 选模板(合格者取回撤最小, 平手取超额较高)</div>
            <table className="w-full text-xs">
              <thead className="text-gray-500">
                <tr className="border-b border-gray-800">
                  <th className="text-left py-1.5">格数</th>
                  <th className="text-right py-1.5">宽度系数</th>
                  <th className="text-right py-1.5">格距</th>
                  <th className="text-right py-1.5">每格数量</th>
                  <th className="text-right py-1.5">选模板段净收益</th>
                  <th className="text-right py-1.5">超额</th>
                  <th className="text-right py-1.5">最大回撤</th>
                  <th className="text-left py-1.5 pl-4">判定</th>
                </tr>
              </thead>
              <tbody>
                {(plan.robust?.candidates ?? []).map((c, i) => (
                  <tr key={i} className="border-b border-gray-800/50">
                    <td className="py-1.5">{c.n_grid}</td>
                    <td className="py-1.5 text-right">{c.width_coef}</td>
                    <td className="py-1.5 text-right font-mono">{c.d ?? '-'}</td>
                    <td className="py-1.5 text-right">{c.qty ?? '-'}</td>
                    <td className="py-1.5 text-right">{fmtPct(c.metrics?.net_pct)}</td>
                    <td className="py-1.5 text-right">{fmtPct(c.metrics?.excess_pct)}</td>
                    <td className="py-1.5 text-right">{fmtPct(c.metrics?.maxdd_pct)}</td>
                    <td className="py-1.5 pl-4">
                      {c.ok ? <span className="text-green-400">合格</span> : <span className="text-gray-500">{c.reason}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {!!plan.robust?.segments?.length && (
          <div className="overflow-x-auto">
            <div className="text-xs text-gray-500 mb-1">后 50% 等分三段独立起账(每段只用段前数据重估线与仓位, 段内冻结)</div>
            <table className="w-full text-xs">
              <thead className="text-gray-500">
                <tr className="border-b border-gray-800">
                  <th className="text-left py-1.5">验证段</th>
                  <th className="text-left py-1.5">区间</th>
                  <th className="text-right py-1.5">格距</th>
                  <th className="text-right py-1.5">每格</th>
                  <th className="text-right py-1.5">净收益</th>
                  <th className="text-right py-1.5">超额</th>
                  <th className="text-right py-1.5">回撤</th>
                  <th className="text-right py-1.5">往返</th>
                  <th className="text-left py-1.5 pl-4">判定</th>
                </tr>
              </thead>
              <tbody>
                {plan.robust.segments.map(s => (
                  <tr key={s.index} className="border-b border-gray-800/50">
                    <td className="py-1.5">#{s.index}</td>
                    <td className="py-1.5 text-gray-400">{s.first} ~ {s.last}</td>
                    <td className="py-1.5 text-right font-mono">{s.d ?? '-'}</td>
                    <td className="py-1.5 text-right">{s.qty ?? '-'}</td>
                    <td className="py-1.5 text-right">{fmtPct(s.metrics?.net_pct)}</td>
                    <td className="py-1.5 text-right">{fmtPct(s.metrics?.excess_pct)}</td>
                    <td className="py-1.5 text-right">{fmtPct(s.metrics?.maxdd_pct)}</td>
                    <td className="py-1.5 text-right">{s.metrics?.round_trips ?? '-'}</td>
                    <td className="py-1.5 pl-4">
                      {s.ok ? <span className="text-green-400">通过</span> : <span className="text-amber-400">{s.reason}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 回放 */}
      <div className="bg-gray-900 border border-gray-800 rounded-lg p-4 space-y-3">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm text-white font-medium">回放(自 {computedCfg?.replayStart ?? form.replayStart} 起, 档价冻结)</span>
          {plan.replay?.ok
            ? (plan.replay_verdict?.ok ? <Badge tone="green">段内判据全部满足</Badge> : <Badge tone="amber">段内判据未全满足</Badge>)
            : <Badge tone="red">不能回放</Badge>}
          {plan.replay?.stop_triggered && <Badge tone="amber">回放中触发止损</Badge>}
          {!plan.replay?.ok && <span className="text-xs text-amber-400">{plan.block_reason}</span>}
          {plan.replay?.stopped && <span className="text-xs text-amber-400">{plan.replay.reason}</span>}
        </div>
        {plan.replay?.ok && metrics && (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
              <Stat label="扣费净收益" value={fmtPct(metrics.net_pct)} tone={metrics.net_pct >= 0 ? 'green' : 'red'} />
              <Stat label="同期底仓持有" value={fmtPct(metrics.bench_pct)} sub="同资金同底仓" />
              <Stat label="超额" value={fmtPct(metrics.excess_pct)} tone={metrics.excess_pct >= 0 ? 'green' : 'red'} />
              <Stat label="收盘最大回撤" value={fmtPct(metrics.maxdd_pct)} tone={metrics.maxdd_pct <= 0.08 ? 'green' : 'red'} />
              <Stat label="完整往返" value={`${metrics.round_trips} 轮`} sub={`成交 ${metrics.trades} 笔`} />
              <Stat label="可交易日占比" value={fmtPct(metrics.tradable_ratio, 0)} sub={`${metrics.tradable_days}/${metrics.calendar_days} 天`} />
              <Stat label="双向穿线不明" value={`${metrics.ambiguous_days} 天`} sub={`上限 ${(metrics.tradable_days * 0.25).toFixed(0)} 天`} />
            </div>
            <div className="overflow-x-auto max-h-80 overflow-y-auto">
              <table className="w-full text-xs">
                <thead className="text-gray-500 sticky top-0 bg-gray-900">
                  <tr className="border-b border-gray-800">
                    <th className="text-left py-1.5">日期</th>
                    <th className="text-left py-1.5">方向</th>
                    <th className="text-right py-1.5">成交价</th>
                    <th className="text-right py-1.5">数量</th>
                    <th className="text-right py-1.5">档位</th>
                    <th className="text-right py-1.5">本笔盈亏</th>
                    <th className="text-right py-1.5">现金</th>
                    <th className="text-right py-1.5">持仓</th>
                    <th className="text-left py-1.5 pl-4">说明</th>
                  </tr>
                </thead>
                <tbody>
                  {plan.replay.trades.map((t, i) => (
                    <tr key={i} className="border-b border-gray-800/50">
                      <td className="py-1.5 text-gray-400">{t.date}</td>
                      <td className="py-1.5">
                        <span className={t.action === 'BUY' ? 'text-blue-400' : t.kind === 'stop' ? 'text-amber-400' : 'text-red-400'}>
                          {t.action === 'BUY' ? '买入' : t.kind === 'stop' ? '止损' : '卖出'}
                        </span>
                        {t.kind === 'base' && <span className="text-gray-500"> · 建仓</span>}
                      </td>
                      <td className="py-1.5 text-right font-mono">{fmtPrice(t.price)}</td>
                      <td className="py-1.5 text-right">{t.shares}</td>
                      <td className="py-1.5 text-right text-gray-500">#{t.level}</td>
                      <td className={`py-1.5 text-right font-mono ${
                        t.pnl == null ? 'text-gray-600' : t.pnl >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                        {t.pnl == null ? '—' : `${t.pnl >= 0 ? '+' : ''}${fmtMoney(t.pnl)}${t.pnl_pct != null ? ` (${(t.pnl_pct * 100).toFixed(2)}%)` : ''}`}
                      </td>
                      <td className="py-1.5 text-right font-mono text-gray-400">{fmtMoney(t.cash)}</td>
                      <td className="py-1.5 text-right">{t.shares_after}</td>
                      <td className="py-1.5 pl-4 text-gray-400">{t.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
        {!!plan.notes?.length && (
          <ul className="text-[11px] text-gray-500 list-disc pl-5 space-y-0.5">
            {plan.notes.map((n, i) => <li key={i}>{n}</li>)}
          </ul>
        )}
        {!!plan.breaks?.blocks?.length && (
          <div className="text-[11px] text-red-400">
            前收断点无法核实: {plan.breaks.blocks.map(b => `${b.date}(${fmtPct(b.gap)})`).join(', ')}
          </div>
        )}
      </div>
    </>
  )
}
