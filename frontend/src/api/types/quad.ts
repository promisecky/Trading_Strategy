// 四标的策略(估值回归 510300/510500 + 趋势确认 159949/588000)类型定义

export interface QuadFinding {
  level: 'danger' | 'warn' | 'info'
  title: string
  detail: string
}

export interface QuadInstrument {
  code: string
  name: string
  kind: 'valuation' | 'trend'
  thesis: string
  rule_text: string
  note: string
  weight_hint: number
  index_name: string
  rows: number
  first: string | null
  last: string | null
  events: number
  ready: boolean
  years?: number
  tr_total_ret?: number
  price_total_ret?: number | null
  dividend_contrib_pp?: number
}

export interface QuadPbStatus {
  rows: number
  first?: string
  last?: string
  pb?: number
  pct_now?: number
  updated?: string | null
}

export interface QuadRefreshState {
  running: boolean
  started_at: string | null
  finished_at: string | null
  result: {
    ok?: { code: string; rows: number; events: number; last: string | null }[]
    errors?: { code: string; error: string }[]
    pb_rows?: number
  } | null
  error: string | null
}

export interface QuadOverview {
  ready: boolean
  instruments: QuadInstrument[]
  pb: Record<string, QuadPbStatus>
  findings: QuadFinding[]
  rules_version: string
  refresh: QuadRefreshState
  last_refresh: { at: string; full: boolean; ok: unknown[]; errors: unknown[]; pb_rows: number } | null
  schedule: Record<string, string>
  server_time: string
}

export interface QuadSeries {
  dates: string[]
  open: (number | null)[]
  high: (number | null)[]
  low: (number | null)[]
  close: (number | null)[]
  raw_close: (number | null)[]
  ma_fast: (number | null)[]
  ma_slow: (number | null)[]
  slope: (number | null)[]
  pb: (number | null)[]
  pb_pct: (number | null)[]
  pb_asof: (string | null)[]
  equity: number[]
  bh: number[]
  drawdown: number[]
  bh_drawdown: number[]
  in_pos: boolean[]
  below_run: number[]
  armed_count: number[]
  atr: (number | null)[]
  vol60: (number | null)[]
}

export interface QuadTrade {
  signal_date: string
  confirm_date: string
  entry_date: string
  entry_px: number
  entry_raw: number
  exit_date: string | null
  exit_px: number | null
  exit_raw: number | null
  ret: number | null
  days: number | null
  peak: number
  trough: number
  weight: number
  trail_armed: boolean
  reason: string
  open: boolean
  drift20: number | null
  drift60: number | null
}

export interface QuadMetrics {
  start: string
  end: string
  days: number
  years: number
  total_ret: number
  cagr: number
  vol: number
  sharpe: number
  sortino: number
  mdd: number
  peak_date: string
  trough_date: string
  recover_date: string | null
  mdd_years: number
  longest_underwater_years: number
  underwater_pct: number
  calmar: number
  n_trades: number
  win_rate: number
  avg_win: number
  avg_loss: number
  profit_factor: number | null
  profit_factor_inf: boolean
  expectancy: number
  avg_hold_days: number
  max_hold_days: number
  worst_trough: number
  best_trade: number
  trades_per_year: number
  max_hold_years: number
  exposure: number
  excess_cagr: number
  excess_total: number
}

export interface QuadCondition {
  key: string
  label: string
  value: string
  ok: boolean
}

export interface QuadGuidance {
  action: 'BUY' | 'SELL' | 'HOLD' | 'WAIT'
  title: string
  weight: number
  signal_date: string | null
  lines: string[]
  watch: QuadCondition[]
}

export interface QuadExecuted {
  action: 'BUY' | 'SELL'
  date: string
  px: number
  signal_date: string
  weight?: number
  reason?: string
}

export interface QuadActionItem {
  code: string
  name: string
  kind?: 'valuation' | 'trend'
  ready?: boolean
  error?: string
  as_of?: string
  action?: 'BUY' | 'SELL' | 'HOLD' | 'WAIT'
  title?: string
  lines?: string[]
  weight?: number | null
  in_pos?: boolean
  pnl?: number | null
  next_trading_day?: string | null
  last_executed?: QuadExecuted | null
  pending_reason?: string
}

export interface QuadActions {
  items: QuadActionItem[]
  need_action: number
  server_time: string
  rules_version: string
}

export interface QuadState {
  as_of: string
  close: number
  raw_close: number
  in_pos: boolean
  entry_date: string | null
  entry_px: number | null
  pnl: number | null
  hold_days: number | null
  weight: number
  trail_armed: boolean
  ma_fast: number | null
  ma_slow: number | null
  slope: number | null
  atr: number | null
  vol60: number | null
  pb: number | null
  pb_pct: number | null
  pb_asof: string | null
  pb_effective_from: string | null
  pb_effective_to: string | null
  below_run: number
  armed_count: number
  armed: boolean
  pending_action: 'buy' | 'sell' | null
  pending_reason: string
  pending_weight: number
  next_trading_day: string | null
  last_executed: QuadExecuted | null
  guidance: QuadGuidance
  conditions: QuadCondition[]
}

export interface QuadNullResult {
  percentile: number
  runs: number
  strategy: number
  median: number
  p10: number
  p90: number
  best: number
  worst: number
}

export interface QuadControl {
  unconditional?: QuadNullResult
  gate?: QuadNullResult
  design?: { runs: number; seed: number; durations: number[]; note: string }
}

export interface QuadFundCross {
  available: boolean
  matched?: { date: string; fund_date: string; kind: string }[]
  missing?: string[]
  extra?: string[]
  prelisting?: string[]
  matched_n?: number
  missing_n?: number
  extra_n?: number
}

export interface QuadAudit {
  alt_source?: string
  idx_source?: string
  em_compared: number
  em_mismatch: number
  em_examples: [string, number][]
  em_max_diff_pct: number
  idx_days: number
  idx_big_days: number
  idx_examples: [string, number][]
  idx_max_dev_pp: number
  div_days: string[]
  split_days: string[]
  calendar_days: number
  gap_days: number
  gap_examples: string[]
  halt_gap_days: number
  halt_gap_examples: string[]
  tr_vs_index: { window: string; etf_tr_cagr: number; index_tr_cagr: number; excess_pp: number } | null
  audit_at: string
  events_vs_fund?: QuadFundCross
}

export interface QuadEvent {
  date: string
  factor: number
  kind: 'div' | 'split'
  note: string
}

export interface QuadPbRank {
  h12?: number
  h36?: number
  cheap_12m?: number | null
  rich_12m?: number | null
  cheap_36m?: number | null
  rich_36m?: number | null
  n_12m?: number
  n_36m?: number
}

export interface QuadBacktest {
  ready: boolean
  hint?: string
  code: string
  name: string
  kind: 'valuation' | 'trend'
  thesis: string
  rule_text: string
  note: string
  weight_hint: number
  index_name: string
  rules_version: string
  cost: number
  params: Record<string, number | string>
  series: QuadSeries
  metrics: QuadMetrics
  benchmark: QuadMetrics
  trades: QuadTrade[]
  events: QuadEvent[]
  state: QuadState
  control: QuadControl
  audit: QuadAudit
  findings: QuadFinding[]
  pb_rank?: QuadPbRank
}

export interface QuadScheduledTask {
  id: string
  label: string
  schedule: string
  purpose: string
  data_flow: { step: string; text: string }[]
  next_run: string | null
  prev_run: string | null
}