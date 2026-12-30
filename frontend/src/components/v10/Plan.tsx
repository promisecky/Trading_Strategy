import { useEffect, useState } from 'react'
import type { V10Line, V10Plan, V10Props } from '../../api/types'
import OrderDesk from './OrderDesk'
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
  return !iso || !Number.isFinite(Date.parse(iso)) || now >= Date.parse(iso)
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
    <OrderDesk {...props} />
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
    : plan.blocked || (!plan.next || !plan.expires || !Number.isFinite(Date.parse(plan.expires))
      || plan.next <= plan.asof || plan.expected !== plan.asof || !plan.rows?.length
      || plan.cash == null || plan.reserved == null || !Number.isFinite(plan.cash + plan.reserved)
      || plan.reserved < 0 || plan.reserved > plan.cash + 0.001
      || plan.rows.some(x => x.quantity && (x.side === 'BUY' ? !x.price || x.price < 0 : x.side !== 'SELL'))
      ? '计划数据不完整，请重新读取行情' : null) || (expired ? '开盘窗口已结束，请在收盘后更新' : null)
  const label = props.data.mode === 'confirmed' ? '成交账' : props.data.mode ? '同步模拟 · 仅供对照' : '历史回测 · 仅供对照'
  return <section>
    <div className="head v-row">
      <span>{label}</span>
      <h2>{block ? '次日计划暂停' : plan.next + ' 开盘计划'}</h2>
      {!block && <span>请提前核对 · 北京时间 09:20 至 09:25 不可撤单</span>}
    </div>
    {block ? <p className="notice" role="alert">{block}。
      {plan.expected !== plan.asof && <>应有行情 <time>{plan.expected ?? '未知'}</time>，实际截至 <time>{plan.asof}</time>。</>}
      可继续查看账本和历史记录。</p>
      : <Tickets plan={plan} {...props} />}
  </section>
}
