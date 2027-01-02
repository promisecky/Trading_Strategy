import type { GridWorkspace } from './useGridWorkspace'
import { Badge, Stat } from './GridDetails'
import { fmtMoney, fmtPct, STOP_LABEL } from './display'
import GridReplay from './GridReplay'

export default function GridResults(workspace: GridWorkspace) {
  const { form, resp, computedCfg, rangeStack, meta, plan, priceDec, fmtPrice, dirty, mismatch, undoRange,
    restoreComputed, lineRows, sizing, guide, showPlan } = workspace
  return (
    <>
      {resp && plan && mismatch && (
        <div className="bg-gray-900 border border-amber-500/30 rounded-lg p-4 text-sm text-amber-400">
          输入框是 {form.code || '空'}, 当前行情仍是 {meta?.code} {meta?.name} —— 先点「加载日K」再计算。
          为避免拿错线, 此处不展示旧结果。
        </div>
      )}

      {resp && plan && !mismatch && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-xs text-gray-400 bg-gray-900/60 border border-gray-800 rounded-lg px-3 py-2">
            <span className="text-gray-500">本次结果对应</span>
            <span className="text-white font-medium">{resp.meta.name}({resp.meta.code})</span>
            <span className="text-gray-500">定价 {plan.selection.start} ~ {plan.selection.end}</span>
            <span className="text-gray-500">回放 {computedCfg?.replayStart ?? form.replayStart}</span>
            <span className="text-gray-500">止损 {STOP_LABEL[plan.stop?.mode ?? 'none']}{plan.stop?.mode !== 'none' ? ` ${((plan.stop?.pct ?? 0) * 100).toFixed(0)}%` : ''}{plan.stop?.keep_lots ? ' · 保留1格底仓' : ''}</span>
            {dirty && (
              <span className="flex items-center gap-2">
                <Badge tone="amber">参数已修改, 请重新计算</Badge>
                {rangeStack.length > 0 && (
                  <button onClick={undoRange} className="px-2 py-0.5 rounded border border-amber-500/40 text-amber-300 hover:bg-amber-500/10">
                    撤销框选
                  </button>
                )}
                {computedCfg && (
                  <button onClick={restoreComputed} className="px-2 py-0.5 rounded border border-gray-700 text-gray-300 hover:text-white">
                    恢复上次计算区间
                  </button>
                )}
              </span>
            )}
          </div>

          {dirty ? <p role="status" className="text-amber-300 text-sm">旧挂单价与份数已隐藏，请重新计算并回放。</p> : !showPlan ? (
            <div className="bg-gray-900 border border-red-500/30 rounded-lg p-4 text-sm text-red-400">
              不出线: {plan.block_reason || '数据不足'}
            </div>
          ) : (
            <>
              {/* 当前买卖指引 */}
              {guide && (
                <div className="bg-gray-900 border border-cyan-500/30 rounded-lg p-4">
                  <div className="flex items-center gap-2 mb-2">
                    <span className="text-sm text-white font-medium">当前买卖指引</span>
                    <Badge tone="blue">行情截止 {guide.as_of} · 收盘 {fmtPrice(guide.close)}</Badge>
                    {guide.stop_triggered && <Badge tone="amber">已止损离场</Badge>}
                    {guide.above_top && <Badge tone="amber">价格已越上沿(空仓等回补)</Badge>}
                    {guide.below_bottom && !guide.stop_triggered && <Badge tone="amber">价格已越下沿(满仓不加档)</Badge>}
                  </div>
                  <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
                    <Stat label="当前模拟持仓" value={`${guide.shares} ${meta?.kind === 'etf' ? '份' : '股'}`}
                      sub={guide.avg_cost != null ? `均价 ${fmtPrice(guide.avg_cost)}` : '空仓'} />
                    <Stat label="可用现金" value={`${fmtMoney(guide.cash)} 元`} />
                    <Stat label={guide.next_buy != null ? `下一买 ${fmtPrice(guide.next_buy)}` : '下一买'}
                      value={guide.next_buy != null ? `${guide.buy_shares} ${meta?.kind === 'etf' ? '份' : '股'}` : '—'}
                      sub={guide.next_buy != null ? `需 ${fmtMoney(guide.buy_cash)} 元 · 距现价 ${fmtPct(guide.dist_buy_pct)}` : '已在最下档'}
                      tone="green" />
                    <Stat label={guide.next_sell != null ? `下一卖 ${fmtPrice(guide.next_sell)}` : '下一卖'}
                      value={guide.next_sell != null ? `${guide.sell_shares} ${meta?.kind === 'etf' ? '份' : '股'}` : '—'}
                      sub={guide.next_sell != null ? `距现价 ${fmtPct(guide.dist_sell_pct)}` : '已在最上档'}
                      tone="red" />
                    <Stat label="止损线" value={plan.stop?.mode === 'line' ? fmtPrice(plan.grid!.lines[0] * (1 - (plan.stop?.pct ?? 0))) : plan.stop?.mode === 'capital' ? fmtPct(plan.stop?.pct) : '不设'}
                      sub={plan.stop?.mode === 'line' ? '收盘跌破即清仓' : plan.stop?.mode === 'capital' ? '浮亏达本金该比例即清仓' : '越界不加档不强平'} />
                    <Stat label="重建方式" value="行情更新后重算" sub="同一区间+同一参数, 结果确定性; 保存的方案点一下即按最新行情重算" />
                  </div>
                  {guide.stopped && <div className="mt-2 text-xs text-amber-400">{guide.stop_reason}</div>}
                </div>
              )}

              {/* 定价 + 仓位 */}
              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-2">
                <Stat label="参考下沿 L(10分位)" value={String(plan.grid!.low_ref)} />
                <Stat label="参考上沿 H(90分位)" value={String(plan.grid!.high_ref)} />
                <Stat label="参考波幅 H−L" value={String(plan.grid!.amplitude)} />
                <Stat label="锚价 A(区间末收盘)" value={String(plan.grid!.anchor)} tone="amber" />
                <Stat label="格距 d" value={String(plan.grid!.d)} sub={`${plan.grid!.n_grid} 格 × 系数 ${plan.grid!.width_coef}`} />
                <Stat label="格距 ÷ 平均日波幅"
                  value={plan.grid!.d_atr != null ? plan.grid!.d_atr.toFixed(2) : '-'}
                  sub={plan.grid!.d_atr == null ? '样本不足'
                    : plan.grid!.d_atr < 0.8 ? '偏密: 来回多为噪声, 利润被手续费吃'
                    : plan.grid!.d_atr > 2.5 ? '偏疏: 一年穿不了几次线'
                    : '合理: 实测平台区(1~1.5 最优)'}
                  tone={plan.grid!.d_atr == null ? 'gray' : plan.grid!.d_atr < 0.8 || plan.grid!.d_atr > 2.5 ? 'amber' : 'green'} />
                <Stat label="每格数量" value={`${sizing?.qty ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`} tone="green" />
                <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                  <div className="text-xs text-gray-500 mb-1">方案等级</div>
                  <div className="mt-1">
                    {plan.grade === '稳健筛选通过' ? <Badge tone="green">稳健筛选通过</Badge> : <Badge tone="amber">仅供参考</Badge>}
                  </div>
                  <div className="text-[11px] text-gray-500 mt-1 leading-snug">
                    {plan.robust?.status === 'pass' ? '分段历史验证全部通过' : (plan.robust?.reason || '未通过稳健验证')}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-6 gap-2">
                <Stat label="初始底仓" value={`${sizing?.base_shares ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`}
                  sub={`成本约 ${fmtMoney(sizing?.base_cost)} 元`} />
                <Stat label="买满全部下档后现金" value={`${fmtMoney(sizing?.cash_left)} 元`}
                  sub={`预留 ${fmtPct(sizing?.reserve_ratio)} ≥ 5%`} />
                <Stat label="最弱相邻档扣费净利率" value={fmtPct(sizing?.weakest_round_net, 3)}
                  sub="要求 ≥0.25%" tone={(sizing?.weakest_round_net ?? 0) >= 0.0025 ? 'green' : 'red'} />
                <Stat label="压力损失(下沿×95%清仓)" value={fmtPct(sizing?.stress_loss_pct)}
                  sub={`${fmtMoney(sizing?.stress_loss)} 元 · 上限 12%`}
                  tone={(sizing?.stress_loss_pct ?? 0) <= 0.12 ? 'green' : 'red'} />
                <Stat label="买满总成本" value={`${fmtMoney(sizing?.total_cost)} 元`} sub={`满仓 ${sizing?.shares_full ?? 0} ${meta?.kind === 'etf' ? '份' : '股'}`} />
                <Stat label="定价区间" value={`${plan.selection.days} 根`} sub={`${plan.selection.first} ~ ${plan.selection.last}`} />
              </div>

              {/* 档价表 */}
              <div className="bg-gray-900 border border-gray-800 rounded-lg p-4">
                <div className="text-sm text-white font-medium mb-2">
                  冻结档价(初始买卖线)与按当前模拟持仓的下一买卖价
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="text-gray-500">
                      <tr className="border-b border-gray-800">
                        <th className="text-left py-1.5">档位</th>
                        <th className="text-left py-1.5">类型</th>
                        <th className="text-right py-1.5">价格</th>
                        <th className="text-right py-1.5">与锚价差</th>
                        <th className="text-left py-1.5 pl-4">当前状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lineRows.map(l => {
                        const isNextBuy = plan.next_buy != null && Math.abs(l.price - plan.next_buy) < 1e-9
                        const isNextSell = plan.next_sell != null && Math.abs(l.price - plan.next_sell) < 1e-9
                        return (
                          <tr key={l.index} className="border-b border-gray-800/50">
                            <td className="py-1.5 text-gray-400">#{l.index}</td>
                            <td className="py-1.5">
                              {l.kind === 'center' ? <span className="text-amber-400">锚线</span>
                                : l.kind === 'buy' ? <span className="text-green-400">初始买线</span>
                                : <span className="text-red-400">初始卖线</span>}
                            </td>
                            <td className="py-1.5 text-right text-white font-mono">{fmtPrice(l.price)}</td>
                            <td className="py-1.5 text-right text-gray-400 font-mono">
                              {(l.price - plan.grid!.anchor).toFixed(priceDec)}
                            </td>
                            <td className="py-1.5 pl-4">
                              {isNextBuy && <Badge tone="green">{l.kind === 'sell' ? '下一买·回补' : '下一买'}</Badge>}
                              {isNextSell && <Badge tone="red">{l.kind === 'buy' ? '下一卖·减仓' : '下一卖'}</Badge>}
                              {!isNextBuy && !isNextSell && <span className="text-gray-600">-</span>}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
                <p className="mt-2 text-[11px] text-gray-600">
                  成交后档位随之移动: 在 36.82 买一格后, 下一卖档是 40.61(锚线), 不必等初始卖线 44.40。
                  止损线为最下档线再下调所选比例(默认 5%), 只在收盘触发。
                </p>
              </div>

              <GridReplay {...workspace} />
            </>
          )}
        </>
      )}
    </>
  )
}
