export const STOP_LABEL: Record<string, string> = {
  none: '不止损(越界不加档、不强平)',
  line: '跌破下沿线止损',
  capital: '本金浮亏止损',
}

export function fmtPct(x?: number | null, digits = 2): string {
  if (x == null) return '-'
  return `${(x * 100).toFixed(digits)}%`
}

export function fmtMoney(x?: number | null): string {
  if (x == null) return '-'
  return x.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}
