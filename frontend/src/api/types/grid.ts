// 日K网格工作台: 不复权日K / 定价线 / 整手仓位 / 稳健筛选 / 回放

export interface GridMeta {
  code: string
  name: string
  kind: 'stock' | 'etf'
  tick: number
  lot: number
  source: string
  first_date: string
  last_date: string
  rows: number
  notes?: string
  fetched_at?: string
}

export interface GridBar {
  date: string
  open: number
  high: number
  low: number
  close: number
  prev_close: number | null
  adj_factor: number
}

export interface GridKlineResponse {
  meta: GridMeta
  bars: GridBar[]
}

export interface GridInstrumentResponse {
  meta: GridMeta
  source: string
  rules_version: string
}

export interface GridLine {
  index: number
  price: number
  kind: 'buy' | 'center' | 'sell'
}

export interface GridDef {
  n_grid: number
  width_coef: number
  low_ref: number
  high_ref: number
  amplitude: number
  anchor: number
  d: number
  d_raw: number
  atr_pct?: number
  d_atr?: number | null
  lines: number[]
  first: string
  last: string
  days: number
}

export interface GridSizing {
  ok: boolean
  qty: number
  base_shares?: number
  base_cost?: number
  lowers_cost?: number
  total_cost?: number
  cash_left?: number
  reserve_ratio?: number
  stress_price?: number
  stress_liq?: number
  stress_loss?: number
  stress_loss_pct?: number
  weakest_round_net?: number
  shares_full?: number
  reason?: string
}

export interface GridSegmentMetrics {
  final_equity: number
  net_pct: number
  bench_pct: number
  excess_pct: number
  maxdd_pct: number
  round_trips: number
  trades: number
  tradable_days: number
  calendar_days: number
  tradable_ratio: number
  ambiguous_days: number
  ambiguous_ratio: number
  cash_end: number
  shares_end: number
}

export interface GridTrade {
  date: string
  action: 'BUY' | 'SELL'
  kind: 'base' | 'grid' | 'stop'
  price: number
  shares: number
  level: number
  note: string
  cash: number
  shares_after: number
  cash_flow?: number
  pnl?: number | null
  pnl_pct?: number | null
  next_buy?: number | null
  next_sell?: number | null
}

export interface GridReplay {
  ok: boolean
  reason: string
  stopped?: boolean
  stop_triggered?: boolean
  trades: GridTrade[]
  equity: { date: string; equity: number; close: number }[]
  ambiguous: number
  failures: string[]
  entry?: { date: string; price: number; shares: number; level: number }
  position?: { shares: number; cash: number; avg_cost: number | null; as_of: string; close: number }
  metrics?: GridSegmentMetrics
}

export interface GridGuidance {
  as_of: string
  close: number
  shares: number
  avg_cost: number | null
  cash: number
  next_buy: number | null
  next_sell: number | null
  buy_shares: number
  buy_cash: number | null
  sell_shares: number
  dist_buy_pct: number | null
  dist_sell_pct: number | null
  in_grid: boolean
  above_top: boolean
  below_bottom: boolean
  stop_triggered: boolean
  stopped: boolean
  stop_reason: string
}

export interface GridBreak {
  date: string
  gap?: number
  factor?: number
  kept?: boolean
  reason?: string
}

export interface GridCandidate {
  n_grid: number
  width_coef: number
  ok: boolean
  reason: string
  d?: number
  qty?: number
  metrics?: GridSegmentMetrics | null
}

export interface GridSegment {
  index: number
  ok: boolean
  reason: string
  first?: string
  last?: string
  lines?: number[]
  d?: number
  qty?: number
  metrics?: GridSegmentMetrics | null
}

export interface GridRobust {
  status: 'pass' | 'fail' | 'skip'
  reason: string
  candidates: GridCandidate[]
  chosen?: { n_grid: number; width_coef: number }
  segments: GridSegment[]
  pick_metrics?: GridSegmentMetrics | null
  trend?: string | null
}

export interface GridPlan {
  rules_version: string
  selection: { start: string; end: string; days: number; first: string | null; last: string | null }
  can_price?: boolean
  can_replay: boolean
  block_reason: string
  notes: string[]
  breaks?: { real_gaps: GridBreak[]; events: GridBreak[]; blocks: GridBreak[]; minors: GridBreak[] }
  grade?: string
  grid?: GridDef
  line_rows?: GridLine[]
  sizing?: GridSizing
  robust: GridRobust
  replay?: GridReplay
  replay_verdict?: { ok: boolean; fails: string[] }
  current_level?: number
  next_buy?: number | null
  next_sell?: number | null
  guidance?: GridGuidance
  stop?: { mode: string; pct: number; keep_lots?: number }
}

export interface GridSearchItem {
  code: string
  name: string
  kind: 'stock' | 'etf'
  kind_label: string
  supported: boolean
  reason: string
}

export interface GridSaved {
  id: number
  title: string
  code: string
  name: string
  sel_start: string
  sel_end: string
  replay_start: string
  capital: number
  commission_bp: number
  min_commission: number
  slippage_bp: number
  stamp_tax_bp: number
  stop_mode: string
  stop_pct: number | null
  keep_lots?: number
  updated_at?: string
}

export interface GridPlanResponse {
  meta: GridMeta
  fees: {
    commission_bp: number
    min_commission: number
    slippage_bp: number
    stamp_tax_bp: number
    capital: number
  }
  plan: GridPlan
}

export interface GridPlanRequest {
  code: string
  sel_start: string
  sel_end: string
  replay_start: string
  capital: number
  commission_bp: number
  min_commission: number
  slippage_bp: number
  stamp_tax_bp: number
  stop_mode?: string
  stop_pct?: number
  keep_lots?: number
}