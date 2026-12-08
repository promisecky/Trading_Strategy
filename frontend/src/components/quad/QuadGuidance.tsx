import type { QuadActions, QuadBacktest } from '../../api/types'
import { ACTION_LABEL, ACTION_STYLE } from './actionStyle'

const pct = (v: number | null | undefined, d = 1) => (v == null ? '-' : `${v >= 0 ? '+' : ''}${(v * 100).toFixed(d)}%`)

/** 首屏操作条: 四个标的"下一交易日开盘该不该动手"一屏看完, 可点击切换。 */
export function QuadActionBar({ data, code, onSelect }: {
  data?: QuadActions
  code: string
  onSelect: (code: string) => void
}) {
  const items = data?.items ?? []
  const need = data?.need_action ?? 0
  const execDay = items.find(i => i.next_trading_day)?.next_trading_day
  return (
    <div className={`rounded-lg border p-3 ${need > 0 ? 'bg-amber-950/20 border-amber-600/60' : 'bg-gray-900 border-gray-800'}`}>
      <div className="flex items-center gap-2 flex-wrap mb-2">
        <h3 className="text-sm font-semibold text-white">下一交易日操作指引</h3>
        <span className={`px-2 py-0.5 rounded text-[11px] ${need > 0 ? 'bg-amber-500/20 text-amber-200' : 'bg-gray-800 text-gray-400'}`}>
          {need > 0 ? `有 ${need} 个标的需操作` : '今日无操作'}
        </span>
        <span className="text-[11px] text-gray-500">
          信号在收盘后生成{execDay ? ` · 执行日 ${execDay} 开盘` : ' · 次一交易日开盘执行'}
          {data?.server_time ? ` · 刷新于 ${data.server_time}` : ''}
        </span>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2">
        {items.map(it => {
          const act = it.action ?? 'WAIT'
          const st = ACTION_STYLE[act] ?? ACTION_STYLE.WAIT
          const active = it.code === code
          return (
            <button key={it.code} onClick={() => onSelect(it.code)}
              className={`text-left rounded border px-2.5 py-2 transition-colors ${st.border} ${active ? 'bg-gray-800/80' : 'bg-gray-950/40 hover:bg-gray-800/50'}`}>
              <div className="flex items-center gap-1.5">
                <span className={`w-1.5 h-1.5 rounded-full ${st.dot}`} />
                <span className="text-[11px] text-gray-300">{it.code} {it.name}</span>
                <span className={`ml-auto px-1.5 py-0.5 rounded text-[10px] font-semibold ${st.badge}`}>{ACTION_LABEL[act]}</span>
              </div>
              <div className={`text-[11px] mt-1 ${st.text}`}>
                {it.error ? `数据异常: ${it.error}` : (it.lines?.[0] ?? it.title ?? '-')}
              </div>
              <div className="text-[10px] text-gray-500 mt-0.5">
                {it.as_of ? `收盘 ${it.as_of}` : ''}
                {it.in_pos && it.pnl != null ? ` · 浮盈 ${pct(it.pnl, 2)}` : ''}
                {!it.in_pos && it.weight != null && it.weight < 0.999 ? ` · 若买入仓位 ${(it.weight * 100).toFixed(0)}%` : ''}
                {it.last_executed ? ` · 已执行 ${it.last_executed.action === 'BUY' ? '买' : '卖'} ${it.last_executed.date}` : ''}
              </div>
            </button>
          )
        })}
        {items.length === 0 && <div className="text-[11px] text-gray-500">操作指引加载中…</div>}
      </div>
    </div>
  )
}

/** 单标的操作卡: 把"末日收盘的信号"翻译成"下一交易日开盘做什么", 并列出现在最上方。 */
export function QuadGuidanceCard({ data }: { data: QuadBacktest }) {
  // 降级容错: 前后端版本不一致(后端未重启/旧缓存)时不得白屏, 明确提示而不是抛错
  const g = data.state.guidance ?? {
    action: 'WAIT' as const,
    title: '操作指引不可用',
    weight: data.state.weight ?? 1,
    signal_date: null,
    lines: ['后端接口未返回操作指引(可能是服务端未重启或版本不一致), 请重启后端后刷新页面'],
    watch: [],
  }
  const st = ACTION_STYLE[g.action] ?? ACTION_STYLE.WAIT
  const exec = data.state.last_executed
  const lines = g.lines ?? []
  const watch = g.watch ?? []
  return (
    <div className={`rounded-lg border ${st.border} bg-gray-900 p-3`}>
      <div className="flex items-center gap-2 flex-wrap">
        <span className={`w-2 h-2 rounded-full ${st.dot}`} />
        <span className={`text-base font-bold ${st.text}`}>{g.title}</span>
        {g.action === 'BUY' && <span className="text-[11px] text-gray-400">仓位 {(g.weight * 100).toFixed(0)}%</span>}
        {g.action === 'SELL' && <span className="text-[11px] text-gray-400">清仓</span>}
        {g.action === 'HOLD' && <span className="text-[11px] text-gray-400">仓位 {(g.weight * 100).toFixed(0)}%</span>}
        <span className="ml-auto text-[11px] text-gray-500">
          信号日 {data.state.as_of} 收盘
          {data.state.next_trading_day ? ` → 执行 ${data.state.next_trading_day} 开盘` : ''}
        </span>
      </div>
      <ul className="mt-1.5 space-y-0.5">
        {lines.map((l, i) => (
          <li key={i} className="text-[11px] text-gray-300 leading-relaxed">
            <span className="text-gray-600 mr-1">·</span>{l}
          </li>
        ))}
      </ul>
      {watch.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {watch.map(c => (
            <span key={c.key} className={`text-[10px] rounded px-1.5 py-0.5 border ${c.ok
              ? 'bg-gray-950/60 border-gray-800 text-gray-400'
              : 'bg-amber-950/30 border-amber-900/50 text-amber-200/90'}`}>
              {c.ok ? '✓' : '○'} {c.label} · {c.value}
            </span>
          ))}
        </div>
      )}
      {exec && (
        <p className="text-[10px] text-gray-500 mt-1.5">
          最近一次已执行: {exec.action === 'BUY' ? '买入' : '卖出'} @{exec.px} ({exec.date}, 信号日 {exec.signal_date})
          {exec.reason ? ` · ${exec.reason}` : ''}
        </p>
      )}
    </div>
  )
}