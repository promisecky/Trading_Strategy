type Amounts = Record<string, number>
export type V10Names = Record<string, string>
export type V10Account = { date: string; cash: number; units: Amounts }
export type V10Line = {
  code: string; side: 'BUY' | 'SELL' | 'WAIT' | 'HOLD' | 'CHECK'; quantity: number; held: number
  close: number; price: number | null; origin: string | null; reserve: number
  budget: number; capacity: number; current: number; target: number; reason: string; observation: string; amount: number; fee: number; details: string[]
}
export type V10Plan = {
  expected: string | null; next: string | null; expires: string | null; blocked: string | null
  asof: string; personal: boolean; rows: V10Line[]; review_in: number
  events: { code: string; date: string; dps: number; pay: string }[]
  value?: number; cash?: number; reserved?: number
}
export type V10Day = V10Account & { nav: number; drawdown: number; value: number; receivable: number; exposure: number }
export type V10SellResult = {
  profit: number; return_pct: number; cost: number; net_proceeds: number; dividend: number
}
export type V10Order = {
  realized?: V10SellResult | null
  date: string; code: string; action: 'BUY' | 'SELL'; signal: string; quote: string; limit: number
  quantity: number; ordered?: number; details: string[]; rule: string; sequence: number; price?: number; fee?: number; cash?: number; reason: string
}
export type V10Bar = {
  date: string; open: number; close: number; low: number; high: number; volume: number
  dps: number | null; split: number | null; adj: number; upper?: number; lower?: number
}
export type V10Bars = { code: string; items: V10Bar[] }
export type V10Mode = 'simulation' | 'confirmed'
export type V10Ticket = {
  date: string; code: string; side: 'BUY' | 'SELL'; origin: string; quote: string; ordered: number
  limit: number; low: number | null; high: number | null; open: number | null; reason: string
}
export type V10Receipt = Pick<V10Ticket, 'code' | 'date' | 'side' | 'origin' | 'ordered'> & {
  quantity: number; price: number; fee: number
}
export type V10Setup = { expiry_after?: string; budget: number; start_date: string; receipts: V10Receipt[] }
export type V10Strategy = 'V10' | 'R22' | 'R32-I'
export type V10Profile = V10Setup & { candidate?: boolean; leader?: boolean; id: string; revision: number; name: string; mode: V10Mode }
export type V10Request = V10Setup & { candidate: boolean; leader: boolean; asof: string; mode: V10Mode }
export type V10Shelf = { active: string; accounts: V10Profile[] }
export type V10Overview = {
  expiry_after?: string | null
  update?: { at?: string; failed?: boolean; message?: string }
  mode?: V10Mode; awaiting?: V10Ticket[]; market_date?: string; today?: string
  version: string; initial: number; names: V10Names; observed: string; plan: V10Plan
  summary: {
    total: number; cagr: number | null; sharpe: number | null; volatility: number | null; longest: number
    fees: number; closed: number; wins: number; avg: number; max: number
    drawdowns: { peak: string; low: string; back: string | null; sessions: number
      calendar: number; to_low: number; mdd: number; loss: number }[]
  }
  daily: V10Day[]
  reference?: number | null
  positions: { code: string; entry: string; days: number; price: number; priced: string; units: number
    value: number; weight: number; profit: number; return_pct: number }[]
  years: Record<string, { dd: number; total: number; profit: number; funds: Amounts }>
  cycles: {
    code: string; entry: string; exit: string | null; signal: string; cost: number; profit: number
    buys: number; sells: number; return_pct: number; mdd10: number | null
    waves: { peak: string; trough: string; rebound: string }[]
  }[]
  funds: Record<string, {
    profit: number; closed: number; wins: number; open: number; days: number; worst: number | null
    mdd10: number | null; waves: number; bought: number
  }>
  orders: V10Order[]
}
export type V10Props = { data: V10Overview; inspect: (code: string, date?: string) => void }
export type V10Save = (profile: V10Profile) => Promise<void>
export type V10Draft = { qty: string; price: string; fee: string; missed: boolean }
export type V10Controls = {
  market: V10Overview; shelf: V10Shelf; selected?: V10Profile; busy: boolean
  choose: (id: string) => void; save: V10Save
}
