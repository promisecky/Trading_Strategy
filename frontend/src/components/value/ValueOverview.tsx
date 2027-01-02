import type { ValueWorkspace } from './useValueWorkspace'
import ValuePoolCardView from './ValuePoolCard'

export default function ValueOverview(workspace: ValueWorkspace) {
  const { tab, poolView, setPoolView, range, setRange, btStart, poolQ, activePoolQ, applyPreset, ov, cards,
    activeCards, activeRebuild, shownCards, nameOf, showKline, sig, buyByCode, sellByCode } = workspace
  if (!ov?.ready) return null
  return (
    <>
      {/* ---------------- 收盘信号 → 次一交易日开盘执行 醒目提醒 ---------------- */}
      {sig && !sig.buys.length && !sig.sells.length && <p role="status" className="text-sm text-gray-300">{ov.last_date} 收盘 · 无新增买卖信号</p>}
      {!sig && <p role="status" className="text-amber-300">信号尚未核实，请等待更新或检查数据。</p>}
      {sig && (sig.buys.length > 0 || sig.sells.length > 0) && (
        <div className="bg-red-950/50 border border-red-700/60 rounded-lg px-3 py-2 flex items-center gap-2 flex-wrap text-xs">
          <span className="text-red-300 font-bold">📌 收盘信号(数据日 {ov.last_date}) · 次一交易日开盘执行:</span>
          {sig.buys.map(b => (
            <span key={`b-${b.code}`} className="px-2 py-0.5 rounded bg-red-500/25 text-red-200 font-semibold">
              买入 {nameOf(b.code) || b.code}({b.code}) · {b.kind === 'main' ? '主信号' : '侧门'} · bias {b.bias.toFixed(3)}
            </span>
          ))}
          {sig.sells.map(s => (
            <span key={`s-${s.code}`} className="px-2 py-0.5 rounded bg-amber-500/25 text-amber-200 font-semibold">
              卖出 {nameOf(s.code) || s.code}({s.code}) · 规则{s.rule}
            </span>
          ))}
          <span className="text-red-400/70 ml-auto">买入金额 = 末日总资产 ÷ 5/笔 · 一字涨停买不进则放弃</span>
        </div>
      )}

      {/* ---------------- 时间范围设置栏(作用于回测区间 + K线/指标图缩放) ---------------- */}
      {(tab === 'backtest' || tab === 'kline') && (
        <div className="bg-gray-900 border border-gray-800 rounded-lg px-3 py-2 flex items-center gap-3 flex-wrap text-xs">
          <span className="text-gray-500">时间范围:</span>
          {[['1年', 1], ['2年', 2], ['3年', 3], ['5年', 5]].map(([label, y]) => (
            <button key={label} onClick={() => applyPreset(y as number)}
              className="px-2 py-1 rounded bg-gray-800 text-gray-300 border border-gray-700 hover:border-gray-500">
              近{label}
            </button>
          ))}
          <button onClick={() => applyPreset(null)}
            className="px-2 py-1 rounded bg-gray-800 text-gray-300 border border-gray-700 hover:border-gray-500">
            全部
          </button>
          <span className="text-gray-600">|</span>
          <input type="date" value={range.start ?? ''} min="2018-01-01"
            onChange={e => setRange(r => ({ ...r, start: e.target.value || undefined }))}
            className="bg-gray-800 border border-gray-700 rounded px-1.5 py-0.5 text-gray-300 [color-scheme:dark]" />
          <span className="text-gray-600">→</span>
          <input type="date" value={range.end ?? ''}
            onChange={e => setRange(r => ({ ...r, end: e.target.value || undefined }))}
            className="bg-gray-800 border border-gray-700 rounded px-1.5 py-0.5 text-gray-300 [color-scheme:dark]" />
          <span className="text-[11px] text-gray-600 ml-auto">
            回测区间 {btStart} → {range.end ?? '最新'} · 指标口径始终为全量回测, 曲线/交易按区间展示 · 最早 2018(估值数据起点)
          </span>
        </div>
      )}

      {/* ---------------- 栏一: 股票池卡片(对标 ETF 流向分析) ---------------- */}
      {tab === 'pool' && (
        <div className="space-y-3">
          <div className="flex items-center gap-2 flex-wrap">
            <div className="flex rounded border border-gray-700 overflow-hidden">
              <button onClick={() => setPoolView('preview')}
                className={`px-3 py-1.5 text-xs transition-colors ${
                  poolView === 'preview' ? 'bg-sky-600/30 text-sky-300' : 'bg-gray-900 text-gray-500 hover:text-gray-300'
                }`}>
                预览池 ({cards.length || '-'}) · 每日重判
              </button>
              <button onClick={() => setPoolView('active')}
                className={`px-3 py-1.5 text-xs transition-colors ${
                  poolView === 'active' ? 'bg-emerald-600/30 text-emerald-300' : 'bg-gray-900 text-gray-500 hover:text-gray-300'
                }`}>
                活跃池 ({activeCards.length}) · 冻结 {activeRebuild}
              </button>
            </div>
            <span className="text-xs text-gray-500">
              {poolView === 'preview'
                ? '预览池: 每日收盘后六道门 as-of 重判, 仅观察候选变化, 不具备买入资格'
                : `活跃池: ${activeRebuild} (季度首日) 冻结, 是唯一买入候选来源; 门标签为冻结日 as-of 快照, 指标为最新日`}
              · 点击卡片查看该股 K 线与买卖点
            </span>
            {!poolQ.data?.hl_ready && (
              <span className="text-amber-400/80 text-xs">K线高低价升级抓取中, K线栏暂以折线显示</span>
            )}
          </div>
          {(poolView === 'preview' ? poolQ.isLoading : activePoolQ.isLoading) ? (
            <div className="text-gray-500 text-center py-16">股票池指标加载中(首次约 30 秒)...</div>
          ) : (poolView === 'preview' ? poolQ : activePoolQ).isError ? (
            <button onClick={() => void (poolView === 'preview' ? poolQ : activePoolQ).refetch()}>股票池加载失败，点击重试</button>
          ) : shownCards.length === 0 ? (
            <div className="text-gray-500 text-center py-16">当前无入池标的 — 可点「重建池」刷新</div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3">
              {shownCards.map(c => (
                <ValuePoolCardView key={c.code} card={c} onShowKline={showKline}
                  showActiveTag={poolView === 'preview'}
                  nextAction={buyByCode.has(c.code) ? 'buy' : sellByCode.has(c.code) ? 'sell' : null} />
              ))}
            </div>
          )}
        </div>
      )}

    </>
  )
}
