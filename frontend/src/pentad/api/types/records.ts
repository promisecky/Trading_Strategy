/** 记录页：全天候区间净值、回撤与宏观四象限输入（只读）。 */

export interface RecordsPnlRow {
  code: string;
  name: string | null;
  sleeve: string;
  weight_start: number;
  close_start: number | null;
  close_end: number | null;
  day_return: number | null;
  contribution: number;
  stale: boolean;
}

export type RecordsStrategy = 'allweather' | 'pure_attack' | 'pure_defense' | 'attack_cash';

export interface RecordsOverviewRow {
  date: string;
  state: string;
  state_before: string;
  regime: string | null;
  is_rebalance: boolean;
  reason: string | null;
  reason_text: string | null;
  nav: number;
  day_return: number | null;
  segment_return: number | null;
  closed_segment_return: number | null;
  drawdown: number | null;
  cash_weight: number | null;
  overlay_exposure_start: number | null;
  overlay_exposure: number | null;
  overlay_vol20: number | null;
  theme_risk_multiplier: number | null;
  positions_count: number;
  macro_date: string | null;
  breadth60: number | null;
  breadth_threshold: number | null;
  up_ratio_ma10: number | null;
  hs300_close: number | null;
  hs300_ma250: number | null;
  hs300_below_ma250: boolean | null;
  risk_condition: boolean | null;
  hs300_nav: number | null;
  hs300_drawdown: number | null;
  data_status: string | null;
  /** 全天候 overview 行附带同日伴生策略净值；纯策略序列里为 null/省略。 */
  pure_attack_nav?: number | null;
  pure_defense_nav?: number | null;
  attack_cash_nav?: number | null;
  pnl: RecordsPnlRow[];
}

export interface RecordsOverviewMeta {
  latest_date: string | null;
  rule_version: string | null;
  qfq_revision: string | null;
  /** 全天候历史结果被重写时递增；用于让记录页本地缓存整体失效。 */
  history_revision?: string | null;
}

export interface RecordsOverview {
  start: string | null;
  end: string | null;
  start_nav: number | null;
  start_hs300: number | null;
  count: number;
  rows: RecordsOverviewRow[];
  meta: RecordsOverviewMeta;
}
