/** 宽基 ETF 一级市场份额流量（etf_flow_daily 物化表读模型，仅宽基）。 */

export interface FlowMeta {
  first_date: string | null;
  latest_date: string | null;
  rows: number;
}

export interface FlowDailyRow {
  date: string;
  amt_yi: number;
  delta_shares_yi: number;
  codes: number;
}

export interface FlowMover {
  code: string;
  name: string | null;
  delta_shares_yi: number;
  amt_yi: number;
}

export interface FlowDayDetail {
  date: string;
  top_in: FlowMover[];
  top_out: FlowMover[];
}

export interface FlowRangeStats {
  total_amt_yi: number;
  total_delta_shares_yi: number;
  trading_days: number;
  top_in: FlowMover[];
  top_out: FlowMover[];
  biggest_days: Array<{ date: string; amt_yi: number }>;
}

export interface FlowCostPoint {
  date: string;
  price: number;
  avg_cost: number | null;
  shares: number;
}

export interface FlowChipBucket {
  price_low: number;
  price_high: number;
  shares: number;
}

export interface FlowCostResponse {
  code: string;
  series: FlowCostPoint[];
  chips: FlowChipBucket[];
  latest_price: number | null;
  latest_cost: number | null;
}

export interface FlowBucket {
  label: string;
  funds: number;
  net_amt_yi: number;
}

export interface FlowIndexPoint {
  date: string;
  level: number;
  avg_cost: number | null;
  units: number;
  money: number;
}

export interface FlowIndexChip {
  level_low: number;
  level_high: number;
  money: number;
}

export interface FlowIndexCostResponse {
  label: string;
  funds: number;
  series: FlowIndexPoint[];
  chips: FlowIndexChip[];
  latest_level: number | null;
  latest_cost: number | null;
  total_money_yi: number;
}

export interface FlowOverviewBucket {
  label: string;
  funds: number;
  net_amt_yi: number;
  latest_level: number | null;
  latest_cost: number | null;
  pnl_pct: number | null;
}

export interface FlowOverviewResponse {
  cum_series: Array<{ date: string; cum_yi: number; day_yi: number }>;
  total_cum_yi: number;
  buckets: FlowOverviewBucket[];
  composite_pnl_pct: number | null;
}
