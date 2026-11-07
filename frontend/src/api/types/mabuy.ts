// 破线买入策略(年线/半年线跌破 + 止盈)类型定义, 与后端 /api/mabuy/* 响应对齐

export type MaBuyKind = 'etf' | 'index_tr' | 'index_px'
export type MaBuyExitRule = 'target' | 'ma_cross_up' | 'trail' | 'time' | 'never'
export type MaBuySignal = 'tr' | 'raw'

export interface MaBuyInstrument {
  code: string
  name: string
  kind: MaBuyKind
  source: string
  note: string
  rows: number
  first: string | null
  last: string | null
  updated: string | null
  signal_days: number
  ready: boolean
  ma250_from: string | null
  dividends: number
  dps_total: number
  years?: number
  tr_total_ret?: number
  tr_cagr?: number
  price_total_ret?: number
  dividend_contrib_pp?: number
}

export interface MaBuyFinding {
  level: 'danger' | 'warn' | 'info'
  title: string
  detail: string
}

export interface MaBuyOptions {
  ma_windows: number[]
  default_ma: number
  exit_rules: { key: MaBuyExitRule; label: string }[]
  default_exit: MaBuyExitRule
  targets: number[]
  default_target: number
  hard_stops: (number | null)[]
  trails: number[]
  holds: number[]
  signal_basis: MaBuySignal[]
  default_cost: number
}

export interface MaBuyOverview {
  ready: boolean
  rules_version: string
  instruments: MaBuyInstrument[]
  options: MaBuyOptions
  findings: MaBuyFinding[]
  refresh: {
    running: boolean
    started_at: string | null
    finished_at: string | null
    result: unknown
    error: string | null
  }
  last_refresh: { refreshed_at?: string; ok?: string[]; errors?: string[]; dropped?: Record<string, string[]> } | null
  seeded_at: string | null
  server_time: string
}

/** 指标(小数为比例, 如 0.0654 = 6.54%; 回撤为负数) */
export interface MaBuyMetrics {
  window: string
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
  exposure?: number
  n_trades?: number
  win_rate?: number
  avg_win?: number
  avg_loss?: number
  profit_factor?: number | null
  profit_factor_inf?: boolean
  expectancy?: number
  avg_hold_days?: number
  max_hold_days?: number
  max_lock_years?: number
  worst_trough?: number
  avg_peak_gain?: number
  trades_per_year?: number
  excess_cagr?: number
  excess_total?: number
  info_ratio?: number
}

export interface MaBuyTrade {
  signal_date: string
  entry_date: string
  entry_px: number
  entry_raw: number
  exit_date: string | null
  exit_px: number | null
  exit_raw: number | null
  ret: number | null
  days: number | null
  lock_years: number | null
  reason: string
  peak: number
  trough: number
  drift20: number | null
  drift60: number | null
  open: boolean
}

export interface MaBuySeries {
  dates: string[]
  close: (number | null)[]
  open: (number | null)[]
  high: (number | null)[]
  low: (number | null)[]
  raw_close: (number | null)[]
  ma: (number | null)[]
  pe: (number | null)[]
  equity: number[]
  bh: number[]
  drawdown: number[]
  bh_drawdown: number[]
  in_pos: boolean[]
}

export interface MaBuyParams {
  ma: number
  exit_rule: MaBuyExitRule
  target_pct: number
  hard_stop_pct: number | null
  trail_pct: number | null
  max_hold: number | null
  exit_ma: number
  cost: number
  cash_rate: number
  signal: MaBuySignal
  entry_buffer_pct: number
  entry_timing: string
  exit_timing: string
  start: string | null
  end: string | null
}

export interface MaBuyBacktest {
  ready: boolean
  hint?: string
  code?: string
  name?: string
  kind?: MaBuyKind
  note?: string
  params?: MaBuyParams
  series?: MaBuySeries
  metrics?: MaBuyMetrics
  benchmark?: MaBuyMetrics
  trades?: MaBuyTrade[]
  dividends?: { ex_date: string; dps: number; dps_tx: number | null; src: string | null }[]
  n?: number
  rules_version?: string
}

export interface MaBuyMatrixRow {
  code: string
  ma: number
  target_pct: number
  n_trades: number
  win_rate: number
  total_ret: number
  cagr: number
  mdd: number
  calmar: number
  sharpe: number
  longest_underwater_years: number
  worst_trough: number
  max_lock_years: number
  exposure: number
  bh_cagr: number
  bh_mdd: number
  bh_sharpe: number
  excess_cagr: number
  window: string
}

export interface MaBuyMatrix {
  rows: MaBuyMatrixRow[]
  codes: string[]
  names: Record<string, string>
  mas: number[]
  targets: number[]
  stop: number | null
  rules_version: string
}

export interface MaBuyQuery {
  code: string
  ma: number
  exit_rule: MaBuyExitRule
  target: number
  stop?: number | null
  trail?: number | null
  hold?: number | null
  exit_ma?: number | null
  cost?: number
  signal?: MaBuySignal
  buffer_pct?: number
  entry_timing?: string
  exit_timing?: string
  start?: string | null
  end?: string | null
}
