import { useState } from 'react'
import type { V10Line, V10Plan, V10Props } from '../../api/types'
import { num, pct, side } from './format'
import './orders.css'

function BrokerCheck({ plan }: { plan: V10Plan }) {
  const [values, set] = useState<Record<string, string>>({})
  const codes = [...new Set(plan.rows.map(x => x.code.slice(0, 6)))]
  const cents = (plan.reserved ?? 0) * 100
  const reserve = Math.ceil(cents - Number.EPSILON * cents) / 100
  const fields = ['cash', ...codes].map(key => {
    const rows = plan.rows.filter(x => x.code.slice(0, 6) === key)
    const held = rows.reduce((n, x) => n + x.held, 0)
    const selling = rows.reduce((n, x) => n + (x.side === 'SELL' ? x.quantity : 0), 0)
    const cash = key === 'cash'
    const required = cash ? reserve : selling
    const raw = values[key] ?? ''
    const valid = (cash ? /^\d+(\.\d{1,2})?$/ : /^\d+$/).test(raw) && Number.isSafeInteger(Math.floor(Number(raw)))
    const gap = required - Number(raw)
    const issue = !raw ? '' : !valid ? '请核对格式' : gap > 0 ? '还差 ' + num(gap, cash ? 2 : 0) + (cash ? ' 元' : ' 份')
      : !cash && Number(raw) !== held ? '与账面份数不同' : ''
    return { key, cash, held, required, raw, issue }
  }).filter(x => x.cash || x.held || x.required)
  const alert = fields.some(x => x.issue)
  return <div className="broker">
    <div className="v-row">
      <b>下单前核对</b>
      <span role="status" className={alert ? 'warn' : 'fresh'}>{alert ? '请暂停并核对差异' :
        fields.every(x => x.raw) ? '输入值满足计划数量和预留要求，仍需核对券商费用' : '可选填 · 仅本页比对，不修改仓位或回单'}</span>
      <button className="link right" onClick={() => set({})}>清空核对值</button>
    </div>
    <p>同一代码合计核对，委托按批次分别执行。买入预算不含当日卖出回款。</p>
    <div className="broker-fields">{fields.map(f => <label key={f.key}>
      {f.cash ? '券商可用现金（元）' : f.key + ' 可卖份数'}
      <small>{f.cash ? '至少预留 ' + num(f.required) : '账面 ' + num(f.held, 0) + ' · 计划卖出 ' + num(f.required, 0)}</small>
      <input inputMode={f.cash ? 'decimal' : 'numeric'} value={f.raw} placeholder="填券商显示值"
        onChange={e => set({ ...values, [f.key]: e.target.value.trim() })} />
      {f.issue && <span className="warn">{f.issue}</span>}
    </label>)}</div>
  </div>
}

function OrderCard({ x, data, inspect }: V10Props & { x: V10Line }) {
  const buy = x.side === 'BUY'
  const code = x.code.slice(0, 6)
  const batch = x.code.endsWith('+') ? '追加仓' : data.names[code + '+'] ? '主仓' : '独立仓'
  return <article className={'execution ' + (buy ? 'buy' : 'sell')}>
    <div className="v-row">
      <b className={buy ? 'gain' : 'loss'}>{side[x.side]} · {code}</b>
      <button className="link" onClick={() => inspect(x.code, x.origin ?? '')}>{data.names[code]} ↗</button>
      <span>{batch} · 信号日 {x.origin}</span>
      <span className="right">批次仓位 {pct(x.current)} → {pct(x.target)}</span>
    </div>
    <div className="order-facts">
      <div>委托份数<strong>{num(x.quantity, 0)} 份</strong>{num(x.quantity / 100, 2)} 手</div>
      <div>{buy ? '买入限价上限' : '卖出方式'}<strong>{buy ? num(x.price, 3) + ' 元' : '开盘卖出'}</strong>
        {buy ? '超限放弃，不追价' : '未设底价，成交价未知'}</div>
      <div>{buy ? '含费预留' : '按前收估计净回款'}<strong>{num(buy ? x.reserve : x.amount - x.fee)} 元</strong>
        估计费用 {num(x.fee)} 元</div>
      <div>批次份数变化<strong>{num(x.held, 0)} → {num(x.held + (buy ? 1 : -1) * x.quantity, 0)}</strong>
        {buy ? '最高买入金额 ' : '前收估算金额 '}{num(x.amount)} 元</div>
    </div>
    <p>{x.reason}</p>
    <details><summary>查看触发指标和仓位依据</summary>{x.details.map(v => <p key={v}>{v}</p>)}</details>
  </article>
}

export default function OrderDesk(props: V10Props) {
  const { plan, mode } = props.data
  const orders = plan.rows.filter(x => x.quantity)
  const buys = orders.filter(x => x.side === 'BUY').length
  const confirmed = mode === 'confirmed'
  const state = confirmed ? '成交账' : mode ? '同步模拟' : '历史回测'
  return <>
    <div className={'desk ' + (confirmed ? 'actual' : '')}>
      <div className="v-row">
        <em>{state}</em>
        <strong>{orders.length ? '卖出 ' + (orders.length - buys) + ' 笔 · 买入 ' + buys + ' 笔'
          : plan.rows.some(x => x.held) ? '维持持仓 · 无新委托' : '空仓等待 · 无新委托'}</strong>
        <span>{confirmed ? '请按券商实际持仓和资金核对' : '仅供分析，请勿按模拟账户下单'}</span>
      </div>
      <div className="order-facts">
        <div>账面现金<strong>{num(plan.cash)} 元</strong></div>
        <div>买入预留（含费）<strong>{num(plan.reserved)} 元</strong></div>
        <div>预留后剩余（不计卖款）<strong>{num((plan.cash ?? 0) - (plan.reserved ?? 0))} 元</strong></div>
        <div>按前收估算总仓位<strong>{pct(plan.rows.reduce((v, x) => v + x.current, 0))} → {pct(plan.rows.reduce((v, x) => v + x.target, 0))}</strong></div>
      </div>
    </div>
    {confirmed && orders.length > 0 && <BrokerCheck key={JSON.stringify([plan.asof, plan.rows])} plan={plan} />}
    {orders.map(x => <OrderCard key={x.code} x={x} {...props} />)}
  </>
}
