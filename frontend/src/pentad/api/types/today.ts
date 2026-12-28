/** 今日数据：盘中广度/沪深300 + 进攻/防御实时排名的按日快照（只读事实）。 */

import type { CoreFactor, DefenseScoreParts } from './rankings';

export interface TodayMarketPoint {
  ts: string;
  time: string;
  breadth60: number | null;
  up_ratio_ma10: number | null;
  above: number;
  below: number;
  valid: number;
  up: number;
  down: number;
  flat: number;
  median_pct: number | null;
  hs300_price: number | null;
  hs300_pct: number | null;
  hs300_vol20?: number | null;
}

export interface TodayMarket {
  trade_date: string;
  as_of: string | null;
  quote_as_of: string | null;
  live: boolean;
  breadth60: number | null;
  up_ratio_ma10: number | null;
  above: number;
  below: number;
  valid: number;
  missing: number;
  up: number;
  down: number;
  flat: number;
  median_pct: number | null;
  hs300: { price: number | null; pct: number | null; ma250?: number | null } | null;
  /** 危险象限标志（settled 宏观事实透传）。 */
  risk_condition?: boolean | null;
  /** 沪深300 20日已实现年化波动率（盘中估算 / 收盘正式事实）。 */
  hs300_vol20?: number | null;
  points: TodayMarketPoint[];
  is_previous?: boolean;
  threshold?: number | null;
  sampling_active?: boolean;
  is_trading?: boolean;
  next_sample_at_ms?: number | null;
  last_sample_at_ms?: number | null;
  sample_interval_sec?: number;
}

export interface TodayQuote {
  price: number | null;
  pct: number | null;
  time: string | null;
}

/** 排名快照行：进攻带六因子/阶段，防御带五项因子/相关性。 */
export interface TodayRankingRow {
  code: string;
  name?: string | null;
  theme?: string | null;
  stage?: string | null;
  stage_text?: string | null;
  last_bar?: string | null;
  last_close?: number | null;
  last_pct?: number | null;
  bars?: number;
  rank?: number | null;
  attack_rank?: number | null;
  attack_score?: number | null;
  score?: number | null;
  core_factors?: CoreFactor[] | null;
  reason_text?: string | null;
  prev_rank?: number | null;
  quote?: TodayQuote | null;
  score_parts?: DefenseScoreParts | null;
  down_capture?: number | null;
  down_excess?: number | null;
  beta?: number | null;
  vol?: number | null;
  dd120?: number | null;
  amount_yi?: number | null;
  corr_max?: number | null;
  corr_with?: string | null;
  selected?: boolean;
  held?: boolean;
  held_weight?: number | null;
  status?: string | null;
  status_kind?: string | null;
}

export interface TodayRankingPayload {
  trade_date: string;
  as_of?: string | null;
  live?: boolean | null;
  scored?: number | null;
  prev_rank_available?: boolean | null;
  corr_cap?: number | null;
  liquidity_cutoff_yi?: number | null;
  rows: TodayRankingRow[];
}

export interface TodayPreviewPosition {
  code: string;
  name?: string | null;
  sleeve?: string | null;
  weight: number;
  weight_start?: number | null;
  contribution?: number | null;
  close?: number | null;
  price_date?: string | null;
  entry_date?: string | null;
  day_return?: number | null;
  stale?: boolean | null;
}

export interface TodayPreviewTrade {
  seq: number;
  code: string;
  name?: string | null;
  action: string;
  prev_weight: number;
  target_weight: number;
  delta_weight: number;
  price?: number | null;
  price_date?: string | null;
  stale?: boolean | null;
  reason?: string | null;
  reason_text?: string | null;
  day_return?: number | null;
}

export type AllweatherPriceMode = 'intraday' | 'close' | 'mixed' | 'carried_close' | string;

export interface AllweatherWarning {
  code: string;
  text: string;
}

export interface AllweatherPnlRow {
  code: string;
  name?: string | null;
  sleeve?: string | null;
  weight_start: number;
  close_start?: number | null;
  close_end?: number | null;
  day_return: number;
  contribution: number;
  stale?: boolean | null;
}

export interface TodayAllweatherPreview {
  status?: string | null;
  engine_rule_version?: string | null;
  date?: string | null;
  previous_state_date?: string | null;
  facts_mode?: string | null;
  macro_source?: string | null;
  ranking_source?: string | null;
  ranking_date?: string | null;
  state_before?: string | null;
  state?: string | null;
  regime?: string | null;
  /** 决策所用危险象限标志（宏观事实透传，供今日页流水线卡）。 */
  macro_risk_condition?: boolean | null;
  /** 今日是否为有效拆分 T+1（插队观察项）。 */
  split_trigger?: boolean | null;
  /** 拆分 T+1 命中当前持仓惩罚的代码列表。 */
  split_hit_codes?: string[] | null;
  is_due?: boolean | null;
  days_since_rebalance?: number | null;
  is_rebalance?: boolean | null;
  reason?: string | null;
  reason_text?: string | null;
  nav_start?: number | null;
  nav?: number | null;
  day_return?: number | null;
  contribution_sum?: number | null;
  cash_weight_start?: number | null;
  cash_weight?: number | null;
  overlay_exposure_start?: number | null;
  overlay_exposure?: number | null;
  overlay_vol20?: number | null;
  theme_risk_multiplier?: number | null;
  turnover?: number | null;
  last_rebalance_date?: string | null;
  last_rebalance_date_start?: string | null;
  trade_count?: number | null;
  data_status?: string | null;
  data_note?: string | null;
  warnings?: AllweatherWarning[];
  skipped?: Array<{ code: string; name?: string | null }>;
  quote_as_of?: string | null;
  price_mode?: AllweatherPriceMode | null;
  pnl?: AllweatherPnlRow[];
  positions?: TodayPreviewPosition[];
  /** 当前实际持仓（换仓前上一正式日持仓按盘中价盯市）；换仓日 positions 是模拟目标。 */
  held_positions?: TodayPreviewPosition[];
  /** 当前实际现金权重（换仓前盯市），与目标 cash_weight 不同。 */
  held_cash_weight?: number | null;
  trades?: TodayPreviewTrade[];
  generated_at?: string | null;
}

export interface TodayOfficial {
  date: string;
  state_before: string;
  state: string;
  regime?: string | null;
  /** 正式记录不含该字段；保留可选以统一读取，回退宏观 section 的 risk_condition。 */
  macro_risk_condition?: boolean | null;
  /** 正式记录不含拆分观察字段；仅盘中 preview 提供。 */
  split_trigger?: boolean | null;
  split_hit_codes?: string[] | null;
  reason: string;
  reason_text?: string | null;
  is_due?: boolean | null;
  is_rebalance?: boolean | null;
  last_rebalance_date?: string | null;
  days_since_rebalance?: number | null;
  nav_start?: number | null;
  nav: number;
  day_return?: number | null;
  contribution_sum?: number | null;
  cash_weight_start?: number | null;
  cash_weight?: number | null;
  overlay_exposure_start?: number | null;
  overlay_exposure?: number | null;
  overlay_vol20?: number | null;
  theme_risk_multiplier?: number | null;
  positions_count?: number | null;
  turnover?: number | null;
  data_status?: string | null;
  data_note?: string | null;
  created_at?: string | null;
  warnings?: AllweatherWarning[];
  pnl?: AllweatherPnlRow[];
  positions?: TodayPreviewPosition[];
  trades?: TodayPreviewTrade[];
}

export interface TodaySnapshot<T> {
  trade_date: string;
  snapshot_at: string;
  payload: T;
  generated_at: string;
}

export type TodaySession = 'pre_open' | 'open' | 'lunch' | 'closed' | 'non_trading';
export type TodayMode = 'settled' | 'intraday' | 'pending_settlement' | 'carried';

/** 今日页时间状态：server 时间、交易时段、正式日与快照日。 */
export interface TodayStatus {
  server_now: string;
  today: string;
  is_trading_day: boolean;
  session: TodaySession;
  mode: TodayMode;
  official_date: string | null;
  data_date: string | null;
  snapshot_date: string | null;
  snapshot_at: string | null;
  settlement_pending: boolean;
  sampling_active: boolean;
  is_trading: boolean;
  next_sample_at_ms: number | null;
  sample_interval_sec: number | null;
  ranking_interval_sec: number;
  retention_days: number;
}

export interface TodayMacroSection {
  source: 'intraday' | 'settled' | 'carried' | 'missing' | string;
  as_of: string | null;
  data: TodayMarket;
}

/** 今日 S6.4.0 轮动/允许建仓节点信息；统一由 /api/today 的 calendar section 提供。 */
export interface TodayCalendar {
  is_rebalance_day: boolean;
  next_rebalance_date: string | null;
  trading_days_to_rebalance: number | null;
  is_entry_day: boolean;
  next_entry_date: string | null;
  trading_days_to_entry: number | null;
}

/** 策略依据：进攻/防御排名快照（/api/today/context）。 */
export interface TodayRankingsSection {
  source: 'intraday' | 'settled' | 'mixed' | 'missing' | string;
  as_of: string | null;
  official_date: string | null;
  attack: TodaySnapshot<TodayRankingPayload> | null;
  defense: TodaySnapshot<TodayRankingPayload> | null;
}

/** 当日盘中 preview 判定跳变统计（只读快照序列）。 */
export interface TodayDecisionFlips {
  samples: number;
  state_flips: number;
  regime_flips: number;
  last_flip_at: string | null;
}

/** /api/today 返回的策略视图元信息；preview 模式携带预估 payload，official 模式复用 official.data。 */
export interface TodayStrategyOverview {
  mode: 'preview' | 'official';
  source: string;
  as_of: string | null;
  preview: TodayAllweatherPreview | null;
  flips?: TodayDecisionFlips | null;
}

/** 组件使用的已解析策略 section（official 模式 data 指向 official.data）。 */
export interface TodayStrategySection {
  mode: 'preview' | 'official';
  source: string;
  as_of: string | null;
  data: TodayAllweatherPreview | TodayOfficial | null;
  flips?: TodayDecisionFlips | null;
}

/** 最新已落库正式记录；同时供当前持仓与策略 official 模式使用。 */
export interface TodayOfficialSection {
  source: 'official';
  as_of: string | null;
  data: TodayOfficial | null;
}

export type TodayRebalanceMode =
  | 'official_today'
  | 'simulated_today'
  | 'planned_today'
  | 'latest_official'
  | 'empty';

export type TodayRebalanceWindowPhase =
  | 'not_rebalance_day'
  | 'pre_window'
  | 'execution_window'
  | 'closed_waiting'
  | 'settled';

export type TodayRebalanceKind = 'scheduled' | 'entry' | 'defense_switch' | 'immediate' | null;

export interface TodayRebalanceWindow {
  phase: TodayRebalanceWindowPhase;
  start: string;
  end: string;
}

export interface TodayRebalanceTrade {
  seq: number;
  code: string;
  name?: string | null;
  action: string;
  prev_weight: number;
  target_weight: number;
  delta_weight: number;
  price?: number | null;
  price_date?: string | null;
  stale?: boolean | null;
  reason?: string | null;
  reason_text?: string | null;
  day_return?: number | null;
}

export interface TodayRebalancePosition {
  code: string;
  name?: string | null;
  sleeve?: string | null;
  weight: number;
  close?: number | null;
  price_date?: string | null;
  stale?: boolean | null;
  entry_date?: string | null;
  day_return?: number | null;
}

export interface TodayRebalanceData {
  mode: TodayRebalanceMode;
  date: string | null;
  is_today: boolean;
  is_due: boolean;
  is_rebalance: boolean;
  rebalance_kind: TodayRebalanceKind;
  reason: string | null;
  reason_text: string | null;
  state_before: string | null;
  state: string | null;
  regime: string | null;
  nav: number | null;
  day_return: number | null;
  contribution_sum: number | null;
  cash_weight_start: number | null;
  cash_weight: number | null;
  turnover: number | null;
  trade_count: number;
  trades: TodayRebalanceTrade[];
  positions: TodayRebalancePosition[];
  pnl: AllweatherPnlRow[];
  warnings: AllweatherWarning[];
  window: TodayRebalanceWindow;
}

export interface TodayRebalanceSection {
  source: 'official' | 'preview' | 'calendar' | 'none';
  as_of: string | null;
  data: TodayRebalanceData;
}

/** 今日页纯进攻伴生策略 section：强制宏观为牛，独立读取 strategy_* 表与纯进攻快照。 */
export interface TodayPureAttackOverview {
  strategy: TodayStrategyOverview;
  official: TodayOfficialSection;
  rebalance: TodayRebalanceSection;
}

export interface TodaySegmentPoint {
  close_start: number;
  close_end: number;
  return: number;
}

/** 最近调仓日 → 最近交易日的只读区间统计。 */
export interface TodaySegment {
  mode: 'current' | 'closed' | 'missing' | string;
  start_date: string | null;
  end_date: string | null;
  trading_days: number;
  /** 最近已结算日是否为换仓日；表示已落库历史，不等同于今日固定节点。 */
  latest_day_was_rebalance: boolean;
  portfolio_return: number | null;
  portfolio_nav_start: number | null;
  portfolio_nav_end: number | null;
  by_code: Record<string, TodaySegmentPoint>;
  warnings?: string[];
}

/** 今日页实时总览（/api/today）：60 秒刷新节奏。 */
export interface TodayOverview {
  status: TodayStatus;
  calendar: TodayCalendar;
  macro: TodayMacroSection;
  strategy: TodayStrategyOverview;
  official: TodayOfficialSection;
  rebalance: TodayRebalanceSection;
  pure_attack: TodayPureAttackOverview;
  /** 伴生策略盘中对照（与 pure_attack 同形）：强制熊市 / 牛攻熊空。 */
  pure_defense: TodayPureAttackOverview;
  attack_cash: TodayPureAttackOverview;
}

/** 策略依据上下文（/api/today/context）：60 秒刷新节奏。 */
export interface TodayContext {
  rankings: TodayRankingsSection;
  segment: TodaySegment;
  pure_attack: {
    segment: TodaySegment;
  };
  pure_defense: {
    segment: TodaySegment;
  };
  attack_cash: {
    segment: TodaySegment;
  };
}
