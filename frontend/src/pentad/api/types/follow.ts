export type Receipt = {
  id: string; kind: 'fill' | 'cash' | 'split'; day: string; code: string
  qty: number; price: number; fee: number; amount: number
}
export type FollowAccount = {
  capital: number; start_date: string; verified: string | null
  join: boolean; fee_bp: number; limit_pct: number; receipts: Receipt[]
}
export type Point = { date: string; value: number; cash?: number; drawdown: number; ret: number }
export type Stats = {
  curve: Point[]; value: number; dd: number; total: number; annual: number | null
  years: { year: string; ret: number | null }[]
}
export type Execution = {
  code: string; date: string; qty: number; price: number; amount: number; fee: number; cash: number; reason: string
}
export type Ledger = Stats & {
  cash: number; fills: Execution[]; issues: string[]; count: number
  holdings: Pick<Execution, 'code'|'qty'|'price'|'amount'>[]
}
export type Instruction = {
  code: string; close: number; target: number; weight: number; held: number
  qty: number; limit: number; fee: number; amount: number; reason: string
}
export type Replay = {
  start: string; first: string; end: string; names: Record<string,string>
  official: Stats; sim: Ledger; real: Ledger
  targets: { code: string; name: string; weight: number; stale: number }[]
  state: {
    state: 'attack'|'defense'|'cash'; rule_version: string; data_status: string
    overlay_exposure: number|null; breadth60: number|null; up_ratio_ma10: number|null
    hs300_close: number|null; hs300_ma250: number|null; reason: string; is_rebalance: number
  }
  plan: { valid_seconds: number; errors: string[]; orders: Instruction[]; reserve: number; remaining: number; origin: string
    left: number; next_day: string|null }
}
