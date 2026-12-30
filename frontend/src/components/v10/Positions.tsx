import type { V10Props } from '../../api/types'
import { num, pct, tone } from './format'

export default function Positions({ data, inspect }: V10Props) {
  const last = data.daily[data.daily.length - 1]
  const gap = last.value - (data.reference ?? last.value)
  if (!data.positions?.length && !data.mode) return null
  return <section>
    <div className="head v-row">
      <h2>持仓核对</h2><span>{last.date} 日终 · {new Set(data.positions.map(x => x.code.slice(0, 6))).size} 只基金 · {data.positions.length} 个批次</span>
      <span>持仓市值 {num(last.value - last.cash - last.receivable)} 元</span>
      {data.reference != null && <span className="right">
        同期模拟资产 {num(data.reference)} 元 · 成交账差额 <b className={tone(gap)}>{gap > 0 ? '+' : ''}{num(gap)} 元</b>
      </span>}
    </div>
    {data.positions?.length ? <div className="scroll records"><table>
      <thead><tr>{['标的', '首笔买入', '持仓交易日', '份数', '估值价', '市值', '仓位', '本轮盈亏', '本轮收益率'].map(t =>
        <th key={t}>{t}</th>)}</tr></thead>
      <tbody>{data.positions.map(x => <tr key={x.code}>
        <td data-label="标的"><button className="link" onClick={() => inspect(x.code)}>{data.names[x.code]} ↗<small>{x.code.slice(0, 6)}{x.code.endsWith('+') ? ' · 追加仓' : ''}</small></button></td>
        <td data-label="首笔买入"><button className="link" onClick={() => inspect(x.code, x.entry)}>{x.entry}</button></td>
        <td data-label="持仓交易日">{x.days}</td><td data-label="份数">{num(x.units, 0)}</td>
        <td data-label="估值价">{num(x.price, 3)}{x.priced !== last.date && <small>{x.priced}</small>}</td>
        <td data-label="市值">{num(x.value)}</td><td data-label="仓位">{pct(x.weight)}</td>
        <td data-label="本轮盈亏" className={tone(x.profit)}>{num(x.profit)}</td><td data-label="本轮收益率" className={tone(x.profit)}>{pct(x.return_pct)}</td>
      </tr>)}</tbody>
    </table><p className="notes">本轮从首次买入至今，包含已卖出部分的盈亏、费用与分红。收益率按本轮累计投入计算。</p></div>
      : <p className="notes">当前没有持仓，空仓期间不计利息。开账前的历史买入无需补单。</p>}
  </section>
}
