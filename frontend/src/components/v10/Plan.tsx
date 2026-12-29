import { useEffect, useState } from 'react'
import type { V10Line, V10Plan, V10Props } from '../../api/types'
import { num, pct, side } from './format'

function useExpired(iso: string | null) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const tick = () => setNow(Date.now())
    tick()
    const timer = window.setInterval(tick, 1000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [iso])
  return !iso || now >= Date.parse(iso)
}

function Line({ item: x, data, inspect }: V10Props & { item: V10Line }) {
  return <tr>
    <td><button className="link" onClick={() => inspect(x.code)}>{data.names[x.code]} ↗</button>
      <small>{x.code.slice(0, 6)}</small></td>
    <td data-label="收盘价">{num(x.close, 3)}</td>
    <td><span className={'pill ' + x.side}>{side[x.side]}</span></td>
    <td data-label="委托参考">{x.price ? "≤ " + num(x.price, 3) : x.side === 'SELL' ? '开盘退出' : '—'}
      {x.origin && <small>信号 {x.origin}</small>}</td>
    <td data-label="持有份数">{num(x.held, 0)}</td>
    <td data-label="委托份数" className={x.side === 'BUY' ? 'gain' : x.side === 'SELL' ? 'loss' : ''}>
      {x.quantity ? num(x.quantity, 0) : '—'}
      {x.quantity > 0 && <small>{num(x.quantity / 100, 2)} 手</small>}</td>
    <td data-label="当前 → 预计仓位">{pct(x.current)} <span className="arrow">→</span> {pct(x.target)}</td>
    <td data-label="预留资金">{x.reserve ? num(x.reserve) : '—'}</td>
    <td className="explain">{x.reason}<small>{x.observation}</small></td>
  </tr>
}

function Tickets({ plan, ...props }: V10Props & { plan: V10Plan }) {
  const orders = plan.rows.filter(x => x.quantity)
  const count = orders.length
  if (plan.blocked) return <p className="notice">{plan.blocked}</p>
  return <>
    <div className="v-row account">
      <b>{count ? count + ' 笔待核对委托' : '无新委托'}</b>
      <span>总资产 <strong>{num(plan.value)}</strong></span>
      <span>可用现金 <strong>{num(plan.cash)}</strong></span>
      <span>买入预留 <strong>{num(plan.reserved)}</strong></span>
      <span>预计总仓位 <strong>{pct(plan.rows.reduce((v, x) => v + x.target, 0))}</strong></span>
    </div>
    {orders.map(x => <article className="execution" key={x.code}>
      <div className="v-row">
        <b className={x.side === 'BUY' ? 'gain' : 'loss'}>{side[x.side]} · {props.data.names[x.code]} {x.code.slice(0, 6)}</b>
        <strong>{num(x.quantity, 0)} 份 · {num(x.quantity / 100, 2)} 手</strong>
        <strong>{x.price ? '买入限价不高于 ' + num(x.price, 3) + ' 元' : '开盘卖出 · 未设置卖价下限'}</strong>
        <span>仓位 {pct(x.current)} → {pct(x.target)}</span>
      </div>
      <p>{x.price ? '最高买入金额' : '按前收估算卖出金额'} {num(x.amount)} 元 · 估算费用 {num(x.fee)} 元 ·
        {x.price ? ' 含费预留 ' + num(x.reserve) : ' 估计净回款 ' + num(x.amount - x.fee)} 元</p>
      <p>{x.reason}</p>
      {x.details.map(v => <p key={v}>{v}</p>)}
    </article>)}
    <div className="scroll ticket"><table>
      <thead><tr>{['标的 / 日 K', '收盘价', '动作', '委托参考', '持有份数', '委托份数', '当前 → 预计仓位', '预留资金', '信号依据'].map(t =>
        <th className={t === '信号依据' ? 'explain' : ''} key={t}>{t}</th>)}</tr></thead>
      <tbody>{plan.rows.map(x => <Line key={x.code} item={x} {...props} />)}</tbody>
    </table></div>
    <div className="notes">
      <p>按 {plan.asof} 收盘价估算仓位，金额单位为元。信号依据中的观察值不作为委托价。{plan.review_in === 0
        ? '下个交易日收盘后检查防守资产。' : '防守资产距下次检查还有 ' + (plan.review_in + 1) + ' 个交易日。'}</p>
      {count > 0 && <p className="warn">买单使用限价，模拟开盘超限则放弃。未成交请核对委托是否仍有效。卖单按开盘模拟，未设卖出底价。停牌、折算或开盘异常须暂停核对，勿直接照单申报。</p>}
      {plan.events.map(e => <span className="event" key={e.code}>{props.data.names[e.code]} {e.date.slice(5)} 除息 {e.dps} 元/份 · {e.pay.slice(5)} 派发</span>)}
    </div>
  </>
}

export default function Plan(props: V10Props & { unavailable: boolean }) {
  const { plan } = props.data
  const expired = useExpired(plan.expires)
  const block = props.unavailable ? '正在核对行情或连接异常，暂停显示委托'
    : plan.blocked || (expired ? '开盘窗口已结束，请在收盘后更新' : null)
  return <section>
    <div className="head v-row">
      <h2>{block ? '次日计划暂停' : plan.next + ' 开盘计划'}</h2>
      {!block && <span>请提前核对 · 北京时间 09:20 至 09:25 不可撤单</span>}
    </div>
    {!props.data.mode && <p className="caption">下方为历史模拟账户。请新建跟投并核对回单来生成个人计划，追加资格取决于实际成交成本。</p>}
    {plan.rows.length > 0 && !block && !!props.data.mode && <p className="caption">{props.data.mode === 'confirmed' ? '成交账 · 请按实际可用资金核对' : '同步模拟 · 仅用于对照，不代表真实仓位'}</p>}
    {block ? <p className="notice" role="alert">{block}。最近应有收盘日 {plan.expected ?? '未知'}，当前数据 {plan.asof}。可继续查看账本和历史记录。</p>
      : <Tickets plan={plan} {...props} />}
  </section>
}
