import { useMemo, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import type { V10Props } from '../../api/types'
import { useV10Bars } from '../../hooks/useV10'
import { candleOption } from './chartOption'
import { num, pct, side, tone } from './format'

export function Candles({ data, inspect, code, date }: V10Props & { code: string; date: string }) {
  const q = useV10Bars(code, data.market_date ?? data.plan.asof)
  const [span, change] = useState(120)
  const bars = useMemo(() => q.data?.items.filter(x => x.date <= data.plan.asof), [q.data, data.plan.asof])
  const orders = useMemo(() => data.orders.filter(x => x.code === code), [data.orders, code])
  const option = useMemo(() => bars?.length && candleOption(bars, orders, date, span).option,
    [bars, orders, date, span])
  const b = date ? bars?.find(x => x.date === date) : bars?.[bars.length - 1]
  const events = useMemo(() => ({
    click: (event: { name?: string; data?: { coord?: [string, number] } }) => {
      const clicked = event.data?.coord?.[0] ?? event.name
      if (clicked && orders.some(x => x.date === clicked || x.signal === clicked)) inspect(code, clicked)
    },
  }), [orders, code, inspect])
  const recent = orders.filter(x => x.price).slice(-1)[0]
  return <section>
    <div className="head v-row">
      <div className="seg">{Object.entries(data.names).map(([c, n]) =>
        <button key={c} aria-pressed={c === code} onClick={() => inspect(c)}>{n}</button>)}</div>
      <div className="seg right">{[60, 120, 250, 10000].map(n =>
        <button key={n} aria-pressed={span === n} onClick={() => change(n)}>{n === 10000 ? '全部' : n + ' 日'}</button>)}</div>
    </div>
    {q.isError ? <p className="notice">{q.error.message} <button className="link" onClick={() => q.refetch()}>重试</button></p>
      : q.isPending ? <div className="notes">读取日线…</div>
      : !bars?.length ? <p className="notice">截至 {data.plan.asof} 该标的尚无可用日线。</p> :
        !b || !option || q.data?.items[q.data.items.length - 1]?.date !== (data.market_date ?? data.plan.asof) ?
        <p className="notice">K 线与账本日期不符，请刷新数据。</p> :
        <div className="plot">
          <div className="v-row">
            <h2>{code}</h2><span>{b.date}</span>
            <span>开 {num(b.open, 3)} 高 {num(b.high, 3)} 低 {num(b.low, 3)} 收 {num(b.close, 3)}</span>
            <span className="right">{date ? <button className="link" onClick={() => inspect(code)}>回到最新</button>
              : recent && <button className="link" onClick={() => inspect(code, recent.date)}>定位最近成交 ↗</button>}</span>
          </div>
          {orders.filter(x => x.date === date || x.signal === date).map(x => <article className="execution" key={x.date}>
            <b>{side[x.action]} · {x.signal} 信号 → {x.date} {x.price ? '成交' : '未成交'}</b> {x.reason}
            {x.details.map(text => <p key={text}>{text}</p>)}
          </article>)}
          <div className="v-row legend"><span className="warn">MA20</span><span className="blue">MA60</span>
            <span style={{ color: '#c4a1fb' }}>MA200</span>{code === '518880' && <span className="loss">黄金上下轨</span>}
            <span className="gain">买入</span><span className="loss">卖出</span><span>下图为成交量（万手）</span></div>
          <ReactECharts key={code + date} option={option} onEvents={events} notMerge style={{ height: 440 }} />
          <p>蜡烛为未复权价，均线用衔接分红和折算后的价格计算并换回当日尺度。点击买卖标记查看交易依据。标记为{data.mode === 'confirmed' ? '已确认回单' : '模拟成交'}。</p>
        </div>}
  </section>
}

export function History({ data, inspect, focus }: V10Props & { focus?: string }) {
  const [filter, change] = useState('')
  const [mode, select] = useState('全部委托')
  const code = focus || filter
  const orders = data.orders.filter(x => (!code || code === x.code) && (mode !== '未成交' || !x.price)).reverse()
  const cycles = data.cycles.filter(x => !code || code === x.code).reverse()
  return <section>
    <div className="head v-row">
      <h2>{focus ? data.names[focus] : '交易明细'}</h2>
      {!focus && <select aria-label="筛选基金" value={filter} onChange={e => change(e.target.value)}>
        <option value="">全部标的</option>
        {Object.entries(data.names).map(([c, n]) => <option value={c} key={c}>{n}</option>)}</select>}
      <span>共 {mode === '持仓轮次' ? cycles.length + ' 轮' : orders.length + ' 笔'}</span>
      <div className="seg right">{['全部委托', '未成交', '持仓轮次'].map(t =>
        <button key={t} aria-pressed={mode === t} onClick={() => select(t)}>{t}</button>)}</div>
    </div>
    <p className="notes">点击执行日或信号日定位日 K，展开触发条件查看指标和成交过程。金额单位为元，触发文字中的分析价不能直接用于申报。</p>
    <div className="scroll ledger">{mode === '持仓轮次' ?
      <table><thead><tr>{['标的', '首次买入', '退出', '买 / 卖笔数', '投入', '盈亏', '收益率', '十日回撤', '波段次数'].map(t =>
        <th key={t}>{t}</th>)}</tr></thead>
        <tbody>{cycles.map(x => <tr key={x.entry + x.code}>
          <td>{data.names[x.code]}</td><td><button className="link" onClick={() => inspect(x.code, x.entry)}>{x.entry}</button></td>
          <td>{x.exit ? <button className="link" onClick={() => inspect(x.code, x.exit || '')}>{x.exit}</button> : '持有中'}</td>
          <td>{x.buys} / {x.sells}</td><td>{num(x.cost)}</td><td className={tone(x.profit)}>{num(x.profit)}</td>
          <td className={tone(x.profit)}>{pct(x.return_pct)}</td><td>{pct(x.mdd10)}</td><td>{x.waves.length}</td>
        </tr>)}</tbody></table> :
      <table><thead><tr>{['标的', '执行日', '信号日', '动作', '保护价', '成交价', '成交 / 委托份数', '费用', '成交后现金', '触发条件'].map(t =>
        <th key={t}>{t}</th>)}</tr></thead>
        <tbody>{orders.map(x => <tr key={x.date + x.code}>
          <td>{data.names[x.code]}</td><td><button className="link" onClick={() => inspect(x.code, x.date)}>{x.date}</button></td>
          <td><button className="link" onClick={() => inspect(x.code, x.signal)}>{x.signal}</button></td><td className={x.action === 'BUY' ? 'gain' : 'loss'}>{side[x.action]}</td>
          <td>{num(x.limit || null, 3)}</td><td>{x.price ? num(x.price, 3) : '未成交'}</td>
          <td>{num(x.price ? x.quantity : 0, 0)} / {num(x.ordered ?? x.quantity, 0)}</td><td>{num(x.fee)}</td><td>{num(x.cash)}</td>
          <td className="explain"><details className="why"><summary>{x.reason}</summary>
            {x.details.map((text, i) => <p key={i}><b>{['触发依据', '排单计算', '执行结果'][i]}</b>{text}</p>)}
          </details></td>
        </tr>)}</tbody></table>}
      {!(mode === '持仓轮次' ? cycles : orders).length && <p className="notes">该条件下没有记录。</p>}
    </div>
  </section>
}
