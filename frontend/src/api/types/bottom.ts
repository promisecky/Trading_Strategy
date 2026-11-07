// 寻底策略(300全收益 vs 二级债基)类型定义, 与后端 /api/bottom/* 响应对齐

export interface BottomMetrics {
  total_pct: number
  cagr_pct: number
  vol_pct: number
  sharpe: number
  maxdd_pct: number
  calmar: number
  rounds: number
  win_pct: number
  open?: number
}

export interface BottomTrade {
  sig_date: string
  entry_date: string
  sell_date: string
  ret_pct: number
}

export interface BottomEpisode {
  start: string
  end: string
  days: number
  n_tranche: number
  ratio: number
  f250: number | null
  f500: number | null
  mdd250: number
}

export interface BottomOverview {
  last_date: string
  base_date: string
  rules_version: string
  params: {
    confirm_days: number
    gap_days: number
    entry_lag_days: number
    alloc_per_entry: number
    add_step_pct: number
  }
  sources: {
    eq: { code: string; name: string; source: string }
    bond: { code: string; name: string; source: string }
  }
  state: {
    ratio: number
    in_zone: boolean
    zone_start: string | null
    zone_days: number
    tranche_today: boolean
    episodes_count: number
    tranches_count: number
  }
  metrics: {
    headline_win10: BottomMetrics
    headline_full: BottomMetrics
    zone_only_win10: BottomMetrics
    tranche_cash_win10: BottomMetrics
    hold250_win10: BottomMetrics
    recross_v1_win10: BottomMetrics
    baseline_eq_win10: BottomMetrics
    baseline_bond_win10: BottomMetrics
    baseline_eq_full: BottomMetrics
  }
  updated_at: string | null
}

export interface BottomSeriesPoint {
  d: string
  e: number
  b: number
  z: 0 | 1
}

export interface BottomSeries {
  base_date: string
  points: BottomSeriesPoint[]
  episodes: BottomEpisode[]
}

export interface BottomBacktestRule {
  metrics: BottomMetrics
  trades: BottomTrade[]
}

export interface BottomBacktest {
  window: '10y' | 'full'
  start: string
  rules: Record<string, BottomBacktestRule>
  curve: { d: string; v: number }[]
  baselines: { eq: BottomMetrics; bond: BottomMetrics }
}

export interface BottomScheduledTask {
  id: string
  label: string
  schedule: string
  purpose: string
  data_flow: { step: string; text: string }[]
  next_run: string | null
  prev_run: string | null
}
