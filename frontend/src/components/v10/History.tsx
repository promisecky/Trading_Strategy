import { useMemo, useRef, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import type { V10Props } from '../../api/types'
import { useV10Bars } from '../../hooks/useV10'
import { candleOption } from './chartOption'
import SellResult from './SellResult'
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
      <div className="seg instruments">{Object.entries(data.names).map(([c, n]) =>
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
            <h2>{data.names[code]} · {code.slice(0, 6)}</h2><span>{b.date}</span>
            <span>开 {num(b.open, 3)} 高 {num(b.high, 3)} 低 {num(b.low, 3)} 收 {num(b.close, 3)}</span>
            <span className="right">{date ? <button className="link" onClick={() => inspect(code)}>回到最新</button>
              : recent && <button className="link" onClick={() => inspect(code, recent.date)}>定位最近成交 ↗</button>}</span>
          </div>
          {orders.filter(x => x.date === date || x.signal === date).map(x => <article className="execution" key={x.date}>
            <b>{side[x.action]} · {x.signal} 信号 → {x.date} {x.price ? num(x.quantity, 0) + ' 份 × ' + num(x.price, 3) + ' 元' : '未成交'}</b> {x.reason}
            {x.realized && <div>本笔卖出盈亏 <SellResult result={x.realized} detailed /></div>}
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

const PAGE_SIZE = 20

function Pager({ total, page, move }: { total: number; page: number; move: (page: number) => void }) {
  if (total <= PAGE_SIZE) return null
  const pages = Math.ceil(total / PAGE_SIZE)
  return <div className="v-row ledger-pages">
    <span aria-live="polite">第 {page * PAGE_SIZE + 1}–{Math.min(total, (page + 1) * PAGE_SIZE)} 条，共 {total} 条</span>
    <button className="link right" disabled={!page} onClick={() => move(page - 1)}>上一页</button>
    <select aria-label="跳转到页" value={page} onChange={event => move(Number(event.target.value))}>
      {Array.from({ length: pages }, (_, i) => <option value={i} key={i}>第 {i + 1} 页</option>)}
    </select>
    <button className="link" disabled={page + 1 === pages} onClick={() => move(page + 1)}>下一页</button>
  </div>
}

export function History({ data, inspect, focus }: V10Props & { focus?: string }) {
  const [filter, change] = useState('')
  const [year, chooseYear] = useState('')
  const [mode, select] = useState('全部委托')
  const [index, jump] = useState(0)
  const top = useRef<HTMLElement>(null)
  const code = focus || filter
  const years = Object.keys(data.years).sort().reverse()
  const orders = data.orders.filter(x => x.date.startsWith(year) && (!code || code === x.code) && (mode !== '未成交' || !x.price))
    .sort((a, b) => b.date.localeCompare(a.date) || a.sequence - b.sequence)
  const cycles = data.cycles.filter(x => x.entry.startsWith(year) && (!code || code === x.code)).reverse()
  const count = mode === '持仓轮次' ? cycles.length : orders.length
  const page = Math.min(index, Math.max(0, Math.ceil(count / PAGE_SIZE) - 1))
  const start = page * PAGE_SIZE
  function move(next: number) {
    jump(next)
    requestAnimationFrame(() => top.current?.scrollIntoView({ block: 'start' }))
  }
  const pager = <Pager page={page} total={count} move={move} />
  return <section ref={top} className="ledger-area">
    <div className="head v-row ledger-tools">
      <h2>{focus ? data.names[focus] : '交易明细'}</h2>
      {!focus && <select aria-label="筛选基金" value={filter} onChange={e => { change(e.target.value); jump(0) }}>
        <option value="">全部标的</option>
        {Object.entries(data.names).map(([c, n]) => <option value={c} key={c}>{n}</option>)}</select>}
      {!focus && years.length > 1 && <select aria-label="筛选年份" value={year} onChange={e => { chooseYear(e.target.value); jump(0) }}>
        <option value="">全部年份</option>
        {years.map(y => <option value={y} key={y}>{y} 年 · {mode === '持仓轮次' ? '首次买入' : '执行'}</option>)}
      </select>}
      <span>共 {mode === '持仓轮次' ? cycles.length + ' 轮' : orders.length + ' 笔'}</span>
      <div className="seg right">{['全部委托', '未成交', '持仓轮次'].map(t =>
        <button key={t} aria-pressed={mode === t} onClick={() => { select(t); jump(0) }}>{t}</button>)}</div>
    </div>
    {!!count && <p className="notes">{mode === '持仓轮次' ? '按首次买入日归类，跨年持仓仍属于买入年。' : '按执行日从近到远，同日按账本顺序。展开触发条件查看依据。'}点击日期查看日 K，金额单位为元。{mode !== '持仓轮次' && ' 本笔卖出盈亏按批次分摊成本，计入双边费用与已确认分红权益。'}</p>}
    {pager}
    {!count ? <p className="notes" role="status">{mode === '未成交' ? '当前范围没有未成交委托。' : '当前范围尚无交易记录。'}</p> :
    <div className="scroll ledger records" key={code + mode + year + page}>{mode === '持仓轮次' ?
      <table><thead><tr>{['标的', '首次买入', '退出', '买 / 卖笔数', '投入', '盈亏', '收益率', '十日回撤', '波段次数'].map(t =>
        <th key={t}>{t}</th>)}</tr></thead>
        <tbody>{cycles.slice(start, start + PAGE_SIZE).map(x => <tr key={x.entry + x.code}>
          <td data-label="标的">{data.names[x.code]}<small>{x.code.slice(0, 6)}</small></td><td data-label="首次买入"><button className="link" onClick={() => inspect(x.code, x.entry)}>{x.entry}</button></td>
          <td data-label="退出">{x.exit ? <button className="link" onClick={() => inspect(x.code, x.exit || '')}>{x.exit}</button> : '持有中'}</td>
          <td data-label="买 / 卖笔数">{x.buys} / {x.sells}</td><td data-label="投入（元）">{num(x.cost)}</td><td data-label="盈亏（元）" className={tone(x.profit)}>{num(x.profit)}</td>
          <td data-label="收益率" className={tone(x.profit)}>{pct(x.return_pct)}</td><td data-label="十日回撤">{pct(x.mdd10)}</td><td data-label="波段次数">{x.waves.length}</td>
        </tr>)}</tbody></table> :
      <table><thead><tr>{['标的', '执行日', '信号日', '动作', '保护价', '成交价', '成交 / 委托份数', '费用', '本笔卖出盈亏', '成交后现金', '触发条件'].map(t =>
        <th key={t}>{t}</th>)}</tr></thead>
        <tbody>{orders.slice(start, start + PAGE_SIZE).map(x => <tr key={x.date + x.code}>
          <td data-label="标的">{data.names[x.code]}<small>{x.code.slice(0, 6)}</small></td><td data-label="执行日"><button className="link" onClick={() => inspect(x.code, x.date)}>{x.date}</button></td>
          <td data-label="信号日"><button className="link" onClick={() => inspect(x.code, x.signal)}>{x.signal}</button></td><td data-label="动作" className={x.action === 'BUY' ? 'gain' : 'loss'}>{side[x.action]}
            {!!x.price && x.ordered != null && x.quantity < x.ordered && <small>部分成交</small>}</td>
          <td data-label="保护价">{num(x.limit || null, 3)}</td><td data-label="成交价">{x.price ? num(x.price, 3) : '未成交'}</td>
          <td data-label="成交 / 委托份数">{num(x.price ? x.quantity : 0, 0)} / {num(x.ordered ?? x.quantity, 0)}</td><td data-label="费用（元）">{num(x.fee)}</td><td data-label="本笔卖出盈亏">{x.realized ? <SellResult result={x.realized} /> : '—'}</td><td data-label="成交后现金">{num(x.cash)}</td>
          <td data-label="触发条件" className="explain"><details className="why"><summary>{x.reason}</summary>
            {x.realized && <p><b>卖出盈亏构成</b><SellResult result={x.realized} detailed /></p>}
            {x.details.map((text, i) => <p key={i}><b>{['触发依据', '排单计算', '执行结果'][i]}</b>{text}</p>)}
          </details></td>
        </tr>)}</tbody></table>}
    </div>}
    {pager}
  </section>
}
