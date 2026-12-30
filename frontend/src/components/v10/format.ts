export const num = (v?: number | null, digits = 2) =>
  v == null ? '—' : v.toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits })
export const pct = (v?: number | null) => v == null ? '—' : num(v) + '%'
export const rate = (n: number, d: number) => d ? pct(n / d * 100) : '—'
export const tone = (v: number) => v > 0 ? 'gain' : v < 0 ? 'loss' : ''
export const wan = (v: number) => num(v / 10000) + ' 万'
export const side = { WAIT: '观望', HOLD: '持有', BUY: '买入', SELL: '卖出', CHECK: '核对' }

export const signed = (v: number) => {
  const rounded = Number(v.toFixed(2))
  return (rounded > 0 ? '+' : '') + num(rounded === 0 ? 0 : rounded)
}
