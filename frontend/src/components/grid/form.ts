export const DEFAULT_CAPITAL = 100_000

export interface Form {
  code: string
  selStart: string
  selEnd: string
  replayStart: string
  capital: number
  commissionBp: number
  minCommission: number
  slippageBp: number
  stampBp: number
  stopMode: 'none' | 'line' | 'capital'
  stopPct: number
  keepLots: number
}

export const EMPTY: Form = {
  code: '', selStart: '', selEnd: '', replayStart: '', capital: DEFAULT_CAPITAL,
  commissionBp: 2.5, minCommission: 5, slippageBp: 3, stampBp: 5,
  stopMode: 'line', stopPct: 0.05, keepLots: 0,
}

export function shiftDate(d: string, days: number): string {
  const t = new Date(`${d}T00:00:00`)
  t.setDate(t.getDate() + days)
  return t.toISOString().slice(0, 10)
}

export function keyOf(f: Form): string {
  return JSON.stringify([
    f.code, f.selStart, f.selEnd, f.replayStart, f.capital,
    f.commissionBp, f.minCommission, f.slippageBp, f.stampBp, f.stopMode, f.stopPct, f.keepLots,
  ])
}
