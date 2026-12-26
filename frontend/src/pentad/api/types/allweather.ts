/** 数据字典 · 全天候日度：每日槽位 + 单日计算详情。 */

export type AllWeatherStatus = 'ok' | 'degraded' | 'blocked' | 'missing';

export interface AllWeatherDayRow {
  date: string;
  computed: boolean;
  status: AllWeatherStatus;
  state_before: string | null;
  state: string | null;
  regime: string | null;
  is_due: boolean | null;
  is_rebalance: boolean | null;
  reason: string | null;
  last_rebalance_date: string | null;
  days_since_rebalance: number | null;
  nav: number | null;
  day_return: number | null;
  segment_return: number | null;
  closed_segment_return: number | null;
  cash_weight: number | null;
  overlay_exposure_start: number | null;
  overlay_exposure: number | null;
  overlay_vol20: number | null;
  theme_risk_multiplier: number | null;
  positions_count: number;
  trade_count: number;
  data_status: string | null;
  data_note: string | null;
  created_at: string | null;
}

export interface AllWeatherSummary {
  days: number;
  computed: number;
  missing: number;
  ok: number;
  degraded: number;
  blocked: number;
  rebalances: number;
  latest_date: string | null;
  last_nav: number | null;
  last_state: string | null;
  latest_status: string | null;
}

export interface AllWeatherDaysPayload {
  start: string | null;
  end: string | null;
  total: number;
  page: number;
  page_size: number;
  summary: AllWeatherSummary;
  rows: AllWeatherDayRow[];
}

export interface AllWeatherState {
  date: string;
  state_before: string;
  state: string;
  regime: string | null;
  is_due: boolean;
  is_rebalance: boolean;
  reason: string;
  reason_text?: string | null;
  last_rebalance_date: string | null;
  days_since_rebalance: number | null;
  nav_start: number | null;
  nav: number;
  day_return: number | null;
  contribution_sum: number | null;
  cash_weight_start: number | null;
  cash_weight: number | null;
  overlay_exposure_start: number | null;
  overlay_exposure: number | null;
  overlay_vol20: number | null;
  theme_risk_multiplier: number | null;
  positions_count: number | null;
  turnover: number | null;
  segment_start_date: string | null;
  segment_start_nav: number | null;
  segment_return: number | null;
  closed_segment_return: number | null;
  macro_date: string | null;
  breadth60: number | null;
  breadth_threshold: number | null;
  up_ratio_ma10: number | null;
  hs300_close: number | null;
  hs300_ma250: number | null;
  hs300_below_ma250: number | null;
  risk_condition: number | null;
  data_status: string | null;
  data_note: string | null;
  rule_version: string | null;
  qfq_revision: string | null;
  created_at: string | null;
}

export interface AllWeatherPosition {
  date: string;
  code: string;
  name: string | null;
  sleeve: string;
  weight: number;
  close: number | null;
  price_date: string | null;
  stale: number;
  entry_date: string | null;
}

export interface AllWeatherPnl {
  date: string;
  code: string;
  name: string | null;
  sleeve: string;
  weight_start: number;
  close_start: number | null;
  close_end: number | null;
  day_return: number | null;
  contribution: number;
  stale: number;
}

export interface AllWeatherTrade {
  date: string;
  seq: number;
  code: string;
  name: string | null;
  action: 'buy' | 'sell' | string;
  prev_weight: number;
  target_weight: number;
  delta_weight: number;
  price: number | null;
  price_date: string | null;
  stale: number;
  reason: string;
}

export interface AllWeatherDayDetail {
  date: string;
  computed: boolean;
  state: AllWeatherState | null;
  positions: AllWeatherPosition[];
  pnl: AllWeatherPnl[];
  trades: AllWeatherTrade[];
}

/** 实际换仓事件（官方账本，月历翻月按需加载）。 */
export interface RebalanceEvent {
  date: string;
  reason: string;
  reason_text: string;
  regime: string | null;
  state_before: string | null;
  state: string | null;
  added: Array<{ code: string; name: string | null }>;
  removed: Array<{ code: string; name: string | null }>;
}

export interface RebalanceEventsResponse {
  count: number;
  events: RebalanceEvent[];
}
