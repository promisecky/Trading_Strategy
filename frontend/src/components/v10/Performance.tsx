import { useMemo, useState } from 'react'
import ReactECharts from 'echarts-for-react'
import type { V10Overview, V10Props } from '../../api/types'
import Positions from './Positions'
import { exportDays, exportOrders } from './download'
import { performanceOption } from './chartOption'
import { num, pct, rate, tone, wan } from './format'

const ranges = ['全部', '近三年', '近一年', '今年'] as const
export function Performance({ data }: { data: V10Overview }) {
  const [period, select] = useState<string>('全部')
  const [position, toggle] = useState(false)
  const { daily, plan } = data
  const days = useMemo(() => {
    if (period === '全部') return daily
    const year = +plan.asof.slice(0, 4)
    const from = period === '今年' ? year + '-01-01' :
      (year - (period === '近一年' ? 1 : 3)) + plan.asof.slice(4)
    return daily.slice(Math.max(0, daily.findIndex(d => d.date >= from) - 1))
  }, [period, plan.asof, daily])
  const { option, total, worst } = useMemo(() => performanceOption(days, position), [days, position])
  if (daily.length < 2) return <section className="notes">
    <h2>首日已建账</h2>
    <p>本金 {num(data.initial)} 元，当前空仓。积累第二个日终净值后展示收益曲线。没有历史持仓需要补买。</p>
  </section>
  return <section>
    <div className="head v-row">
      <h2>组合收益</h2><span className="blue">收益 {pct(total)}</span><span className="loss">最大回撤 {pct(worst)}</span>
      <div className="seg right">{ranges.map(r => <button key={r} aria-pressed={period === r}
        onClick={() => select(r)}>{r}</button>)}</div>
    </div>
    <div className="plot">
      <div className="v-row"><span>{days[0].date} 至 {plan.asof} · 连续账户区间收益</span>
        <div className="seg right">{['回撤', '仓位'].map((label, i) =>
          <button key={label} aria-pressed={position === !!i} onClick={() => toggle(!!i)}>{label}</button>)}</div>
      </div>
      <div className="v-row plot-key"><span className="blue">━ 区间收益</span><span className="loss">━ {position ? '总仓位' : '区间回撤'}</span></div>
      <ReactECharts option={option} notMerge style={{ height: 360 }} />
      <p>拖动下方滑块放大时间轴，区间统计随上方周期切换。数据为{data.mode === 'confirmed' ? '个人回单记账' : '模拟账户'}的日终值。</p>
    </div>
  </section>
}

export function Analysis({ data, inspect }: V10Props) {
  const { names, funds, summary: s, years } = data
  const codes = Object.keys(names)
  return <>
    <div className="v-row exports">
      <span>完整{data.mode === 'confirmed' ? '回单' : '模拟'}记录 · CSV</span>
      <button className="link" onClick={() => exportDays(data)}>导出每日账本 ↓</button>
      <button className="link" onClick={() => exportOrders(data)}>导出全部委托 ↓</button>
    </div>
    <Performance data={data} />
    <Positions data={data} inspect={inspect} />
    <section><div className="head v-row"><h2>年度收益与归因</h2><span>单位为万元 · 盈亏含分红、浮盈及交易费</span></div>
      <div className="scroll records"><table>
        <thead><tr><th>年份</th><th>收益率</th><th>年内回撤</th><th>盈亏</th>
          {codes.map(c => <th key={c}>{names[c]}</th>)}</tr></thead>
        <tbody>{Object.entries(years).reverse().map(([y, x]) => <tr key={y}>
          <td data-label="年份">{y}</td><td data-label="收益率" className={tone(x.total)}>{pct(x.total)}</td><td data-label="年内回撤" className="loss">{pct(x.dd)}</td>
          {[x.profit, ...codes.map(c => x.funds[c])].map((n, i) =>
            <td data-label={i ? names[codes[i - 1]] : '盈亏'} key={i} className={tone(n)}>{n == null ? '—' : num(n / 10000)}</td>)}
        </tr>)}</tbody>
      </table></div><p className="notes">每年承接前一交易日持仓与净值。首尾年只覆盖回测区间，年内回撤从上年底重新计算。</p>
    </section>
    <section><div className="head v-row"><h2>标的表现</h2><span>共计交易费 {num(s.fees)} 元 · 最高仓位 {pct(s.max)}</span></div>
      <div className="scroll records"><table><thead><tr>
        {['标的', '累计盈亏', '持仓天数', '买入笔数', '平仓轮次', '胜率', '最差轮次', '入场十日最深回撤', '持有中波段'].map(t => <th key={t}>{t}</th>)}
      </tr></thead><tbody>{Object.entries(funds).map(([c, x]) => <tr key={c}>
        <td data-label="标的"><button className="link" onClick={() => inspect(c)}>{names[c]} ↗</button></td>
        <td data-label="累计盈亏" className={tone(x.profit)}>{wan(x.profit)}</td><td data-label="持仓天数">{x.days}</td><td data-label="买入笔数">{x.bought}</td><td data-label="平仓轮次">{x.closed}</td>
        <td data-label="胜率">{rate(x.wins, x.closed)}</td><td data-label="最差轮次">{pct(x.worst)}</td><td data-label="入场十日最深回撤">{pct(x.mdd10)}</td><td data-label="持有中波段">{x.waves}</td>
      </tr>)}</tbody></table></div>
      <p className="notes">十日回撤可延伸到平仓后。持有中波段统计回落和随后反弹均达到 8% 的次数。</p>
    </section>
    <section><div className="head v-row"><h2>最深十次回撤</h2>{!s.drawdowns.length && <span>尚无回撤</span>}<span>最长未创新高 {s.longest} 个交易日</span></div>
      <div className="scroll records"><table><thead><tr>
        {['前高', '谷底', '修复日', '回撤', '资产减少', '下跌交易日', '总交易日', '自然日'].map(t => <th key={t}>{t}</th>)}
      </tr></thead><tbody>{s.drawdowns.slice(0, 10).map(x => <tr key={x.peak}>
        <td data-label="前高">{x.peak}</td><td data-label="谷底">{x.low}</td><td data-label="修复日">{x.back || '未修复'}</td><td data-label="回撤" className="loss">{pct(x.mdd)}</td>
        <td data-label="资产减少">{wan(x.loss * data.initial / 100)}</td><td data-label="下跌交易日">{x.to_low}</td><td data-label="总交易日">{x.sessions}</td><td data-label="自然日">{x.calendar}</td>
      </tr>)}</tbody></table></div>
    </section>
  </>
}
