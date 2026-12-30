import type { V10SellResult } from '../../api/types'
import { num, signed, tone } from './format'

export default function SellResult({ result, detailed = false }: { result: V10SellResult; detailed?: boolean }) {
  return <span className="sell-result">
    <span className={tone(result.profit)}>{signed(result.profit)} 元</span>
    <small className={tone(result.return_pct)}>{signed(result.return_pct)}%</small>
    {detailed && <small>分摊买入成本 {num(result.cost)} 元 · 卖出净额 {num(result.net_proceeds)} 元 · 分摊分红 {num(result.dividend)} 元</small>}
  </span>
}
