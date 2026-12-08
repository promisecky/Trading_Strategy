import type { QuadEvent, QuadTrade } from '../../api/types'

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)
const num = (v: number | null | undefined, d = 3) => (v == null ? '-' : v.toFixed(d))

/** 逐笔交易明细: 信号/确认/成交/离场 + 持仓期峰谷 + 卖后漂移(判断卖早/卖晚)。 */
export function QuadTrades({ trades }: { trades: QuadTrade[] }) {
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3 overflow-x-auto">
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <h3 className="text-sm font-semibold text-white">逐笔交易与归因 ({trades.length} 笔)</h3>
        <span className="text-[11px] text-gray-500">
          前复权价=分红再投资后口径, 括号内为当日真实成交价 · 仓位&lt;100% 为目标波动率缩仓(入场时定, 持仓不调) · 卖后20/60日为正说明卖早了
        </span>
      </div>
      <table className="w-full text-[11px] whitespace-nowrap">
        <thead>
          <tr className="text-gray-500 border-b border-gray-800">
            {['信号日', '确认日', '买入日', '买入价(真实)', '仓位', '卖出日', '卖出价(真实)', '收益', '持仓', '期间峰值', '期间谷值', '卖后20日', '卖后60日', '出场原因'].map(h => (
              <th key={h} className="px-2 py-1 text-right font-normal">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {trades.map((t, i) => (
            <tr key={i} className="border-b border-gray-800/60 hover:bg-gray-800/40">
              <td className="px-2 py-1 text-right text-gray-500">{t.signal_date}</td>
              <td className="px-2 py-1 text-right text-gray-600">{t.confirm_date !== t.signal_date ? t.confirm_date : '—'}</td>
              <td className="px-2 py-1 text-right text-gray-300">{t.entry_date}</td>
              <td className="px-2 py-1 text-right text-gray-400">
                {num(t.entry_px)}<span className="text-gray-600"> ({num(t.entry_raw)})</span>
              </td>
              <td className={`px-2 py-1 text-right ${t.weight < 0.999 ? 'text-amber-400' : 'text-gray-500'}`}>
                {(t.weight * 100).toFixed(0)}%
              </td>
              <td className="px-2 py-1 text-right text-gray-300">{t.exit_date ?? '持仓中'}</td>
              <td className="px-2 py-1 text-right text-gray-400">
                {t.exit_px != null ? <>{num(t.exit_px)}<span className="text-gray-600"> ({num(t.exit_raw)})</span></> : '—'}
              </td>
              <td className={`px-2 py-1 text-right font-semibold ${(t.ret ?? 0) >= 0 ? 'text-red-400' : 'text-green-400'}`}>
                {pct(t.ret, 2)}
              </td>
              <td className="px-2 py-1 text-right">{t.days != null ? `${t.days}日` : '—'}</td>
              <td className="px-2 py-1 text-right text-red-400/80">{pct(t.peak)}</td>
              <td className="px-2 py-1 text-right text-green-400/80">{pct(t.trough)}</td>
              <td className="px-2 py-1 text-right text-gray-500">{pct(t.drift20)}</td>
              <td className="px-2 py-1 text-right text-gray-500">{pct(t.drift60)}</td>
              <td className="px-2 py-1 text-right text-gray-400">{t.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** 分红/份额折算事件(全收益重建的依据), 与基金公告的核对结果由 QuadAudit 展示。 */
export function QuadEvents({ events }: { events: QuadEvent[] }) {
  return (
    <div className="bg-gray-900 border border-gray-800 rounded-lg p-3">
      <div className="flex items-center gap-2 mb-2 flex-wrap">
        <h3 className="text-sm font-semibold text-white">除权事件 ({events.length})</h3>
        <span className="text-[11px] text-gray-500">
          分红按除息日前收盘再投资; 份额折算用后复权收益还原当日真实收益
        </span>
      </div>
      {events.length === 0 ? (
        <p className="text-[11px] text-gray-500">该标的无分红/折算事件(价格即全收益)。</p>
      ) : (
        <table className="w-full text-[11px] whitespace-nowrap">
          <thead>
            <tr className="text-gray-500 border-b border-gray-800">
              {['日期', '类型', '累计因子滑移', '明细'].map(h => (
                <th key={h} className="px-2 py-1 text-right font-normal">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {events.map((e, i) => (
              <tr key={i} className="border-b border-gray-800/60">
                <td className="px-2 py-1 text-right text-gray-300">{e.date}</td>
                <td className={`px-2 py-1 text-right ${e.kind === 'split' ? 'text-amber-400' : 'text-sky-400'}`}>
                  {e.kind === 'split' ? '份额折算' : '分红除息'}
                </td>
                <td className="px-2 py-1 text-right text-gray-400">{(e.factor - 1 >= 0 ? '+' : '')}{((e.factor - 1) * 100).toFixed(2)}%</td>
                <td className="px-2 py-1 text-right text-gray-500">{e.note || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}