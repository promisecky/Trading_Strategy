import { useState } from 'react'
import type { V10Draft, V10Overview, V10Profile, V10Receipt, V10Save, V10Ticket } from '../../api/types'
import { num, side } from './format'

const blank: V10Draft = { qty: '', price: '', fee: '', missed: false }
function receipt(t: V10Ticket, draft: V10Draft): V10Receipt {
  const { code, origin, date, side, ordered } = t
  return { code, origin, date, side, ordered, quantity: draft.missed ? 0 : Number(draft.qty),
    price: draft.missed ? 0 : Number(draft.price), fee: draft.missed ? 0 : Number(draft.fee) }
}

function invalid(t: V10Ticket, draft: V10Draft) {
  if (draft.missed) return ''
  const { price, qty, fee } = draft
  if (!/^\d+$/.test(qty) || Number(qty) < 1 || Number(qty) > t.ordered) return '填写实际成交份数，不可超过委托。'
  if (Number(qty) % 100 && (t.side === 'BUY' || Number(qty) !== t.ordered)) return '按整手填写，清仓零头需一次卖完。'
  if (!/^\d+(\.\d{1,8})?$/.test(price) || !t.low || !t.high || Number(price) < t.low || Number(price) > t.high)
    return '均价须在当日最低与最高价之间，最多八位小数。'
  if (t.side === 'BUY' && Number(price) > t.limit) return '请核对买入保护价和成交均价。'
  if (!/^\d+(\.\d{1,2})?$/.test(fee)) return '填写实际费用，最多两位小数。'
  if (Number(fee) >= Number(price) * Number(qty)) return '费用不能达到或超过成交金额。'
  return ''
}

export default function Receipts({ data, profile, save, busy }: {
  data: V10Overview; profile: V10Profile; save: V10Save; busy: boolean
}) {
  const orders = data.awaiting ?? []
  const [failure, fail] = useState('')
  const [values, set] = useState<Record<string, V10Draft>>({})
  const ready = orders.filter(t => !invalid(t, values[t.code] ?? blank)).length
  const incomplete = ready !== orders.length
  const fills = orders.map(t => receipt(t, values[t.code] ?? blank))
  return <section className="reconcile">
    <div className="head v-row">
      <h2>{orders[0].date} · 待核对 {orders.length} 笔</h2>
      <span role="status" className="fresh">已填妥 {ready} / {orders.length} 笔 · {incomplete ? '请逐笔填写或标记未成交' : '请确认后保存'}</span>
      <span className="warn">账本停在 {data.plan.asof} 收盘，核对后再生成后续计划</span>
    </div>
    <form onSubmit={e => {
      e.preventDefault()
      if (incomplete || busy) return
      fail('')
      void save({ ...profile, receipts: profile.receipts.concat(fills) }).catch(() => {
        fail('回单未保存。请核对输入和页面上方的错误提示，再重新提交。')
      })
    }}>
      <p>请按券商成交回单录入。未下单或没有成交请明确勾选未成交，下一日的资金与仓位将根据你的记录重算。</p>
      {orders.map((t, i) => {
        const x = values[t.code] ?? blank
        const f = fills[i]
        const message = invalid(t, x)
        const edit = (fields: Partial<V10Draft>) => set({ ...values, [t.code]: { ...x, ...fields } })
        return <fieldset disabled={busy} key={t.code}>
          <div className="v-row">
            <span className="check-no">第 {i+1} 笔</span>
            <strong>{data.names[t.code]} · {t.code.slice(0, 6)}</strong>
            <b className={t.side === 'BUY' ? 'gain' : 'loss'}>{side[t.side]} {num(t.ordered, 0)} 份</b>
            {t.limit > 0 && <span>上限 {num(t.limit, 3)} 元</span>}
            <span>开盘 {num(t.open, 3)} · 日内 {num(t.low, 3)} 至 {num(t.high, 3)}</span>
          </div>
          <p>信号日 {t.origin} · {t.reason}</p>
          <div className="v-row receipt-inputs">
            <label className="miss"><input type="checkbox" checked={x.missed}
              onChange={e => edit({ missed: e.target.checked })} /> 未成交</label>
            <label>成交份数<input disabled={x.missed} inputMode="numeric" value={x.qty} onChange={e => edit({ qty: e.target.value })} /></label>
            <label>成交均价（元）<input disabled={x.missed} inputMode="decimal" value={x.price} onChange={e => edit({ price: e.target.value })} /></label>
            <label>总费用（元）<input disabled={x.missed} inputMode="decimal" value={x.fee} onChange={e => edit({ fee: e.target.value })} /></label>
            {!x.missed && <button type="button" className="link" onClick={() => edit({ qty: String(t.ordered) })}>填入全部份数</button>}
          </div>
          <p className={message ? '' : 'fresh'}>{message || (x.missed ? '本单不改变份数和现金。' :
            (f.quantity < t.ordered ? '部分成交 · ' : '') + (t.side === 'BUY' ? '支出 ' : '收入 ') +
            num(f.quantity * f.price + (t.side === 'BUY' ? f.fee : -f.fee)) + ' 元')}</p>
        </fieldset>
      })}
      {failure && <p role="alert" className="warn">{failure}</p>}
      <div className="receipt-actions">
      {incomplete ? <span>还有 {orders.length - ready} 笔待填写</span> : <p className="fresh">成交 {fills.filter(x => x.quantity > 0).length} 笔 · 未成交 {fills.filter(x => !x.quantity).length} 笔 ·
        本批现金净变化 {num(fills.reduce((sum, x) => sum + (x.side === 'BUY' ? -1 : 1) * x.quantity * x.price - x.fee, 0))} 元（含费用）</p>}
      <button className="primary" disabled={busy || incomplete}>{busy ? '核对中…' : '确认当日回单并重算'}</button>
      </div>
    </form>
  </section>
}
