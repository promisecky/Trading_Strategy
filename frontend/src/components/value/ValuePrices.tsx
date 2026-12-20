import type { ValueWorkspace } from './useValueWorkspace'
import ValueStockKline from './ValueStockKline'
import ValueIndicatorsChart from './ValueIndicatorsChart'

export default function ValuePrices(workspace: ValueWorkspace) {
  const { tab, klineCodes, setKlineCodes, range, ov, heldCodes, nameOf, klineCandidates, klineResults,
    toggleKline } = workspace
  if (!ov?.ready) return null
  const positions = Object.entries(ov.positions ?? {})
  return (
    <>
      {/* ---------------- 栏三: 个股K线(对标 ETF 走势对比) ---------------- */}
      {tab === 'kline' && (
        <div className="space-y-4">
          <div className="flex items-center gap-3 flex-wrap text-xs">
            <button
              onClick={() => setKlineCodes(prev => [...new Set([...prev, ...heldCodes])])}
              disabled={heldCodes.length === 0}
              className="shrink-0 px-2.5 py-1 rounded bg-sky-600/20 text-sky-300 border border-sky-500/40 hover:bg-sky-600/30 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              一键选中持仓({heldCodes.length})
            </button>
            <span className="text-gray-500">勾选查看(股票池 ∪ 持仓):</span>
            {klineCandidates.map(code => {
              return (
                <label key={code} className="flex items-center gap-1.5 cursor-pointer select-none">
                  <input type="checkbox" checked={klineCodes.includes(code)} onChange={() => toggleKline(code)}
                    className="accent-sky-500 w-3.5 h-3.5" />
                  <span className={klineCodes.includes(code) ? 'text-gray-300' : 'text-gray-600'}>
                    {code} {nameOf(code)}
                  </span>
                </label>
              )
            })}
          </div>

          {klineCodes.length === 0 ? (
            <div className="text-gray-500 text-center py-16">未选择任何股票 — 在上方勾选, 或到股票池点卡片</div>
          ) : (
            <div className="space-y-6">
              {klineResults.map((r, i) => {
                const code = klineCodes[i]
                if (r.isLoading) return <div key={code} className="bg-gray-900 border border-gray-800 rounded-lg p-6 text-gray-500 text-sm">{code} K线与指标加载中...</div>
                if (r.error || !r.data) return <div key={code} className="bg-gray-900 border border-gray-800 rounded-lg p-6 text-red-400 text-sm">{code} 加载失败</div>
                const d = r.data.kline
                const st = r.data.st
                return (
                  <div key={code} className="bg-gray-900 border border-gray-800 rounded-lg p-3">
                    <div className="flex items-center gap-3 mb-1 flex-wrap">
                      <h3 className="text-sm font-semibold text-white">
                        {d.code} {d.name}
                        <button onClick={() => toggleKline(code)} className="ml-2 text-[11px] text-gray-600 hover:text-red-400">移除</button>
                      </h3>
                      <span className="text-[11px] text-gray-400">
                        独立策略视角(全仓只做这一只): {st.round_count} 轮
                        {st.round_count > 0 && (
                          <>
                            <span className="ml-1.5">胜率 {st.win_rate_pct}%</span>
                            <span className={`ml-1.5 ${st.total_return_pct >= 0 ? 'text-red-400' : 'text-green-400'}`}>
                              累计 {st.total_return_pct >= 0 ? '+' : ''}{st.total_return_pct}%
                            </span>
                          </>
                        )}
                        {st.holding && <span className="text-amber-400 ml-1.5">独立视角持仓中</span>}
                        {positions.some(([c]) => c === code) && <span className="text-sky-400 ml-1.5">组合持仓中</span>}
                      </span>
                    </div>
                    <ValueStockKline data={{ ...d, trades: st.trades }} group={`valueKline-${code}`} range={range} />
                    <div className="mt-1 text-[11px] text-gray-600">选股指标: PE上限20 · 股息率门槛3% · bias 0.88主买/0.90侧门/1.08离场 · 与上方K线联动缩放</div>
                    <ValueIndicatorsChart ind={r.data.ind} group={`valueKline-${code}`} range={range} />
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}

    </>
  )
}
