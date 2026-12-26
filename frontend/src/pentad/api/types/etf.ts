/** 分类/行业/板块值由后端元数据表动态维护，前端按字符串处理。 */
export type EtfCategoryValue = string;
export type EtfIndustryValue = string;
export type EtfBoardValue = string;

export interface EtfCategoryInfo {
  value: EtfCategoryValue;
  label: string;
  description: string;
  sort_order: number;
  allow_industry: boolean;
  allow_board: boolean;
}

export interface EtfIndustryInfo {
  value: EtfIndustryValue;
  label: string;
  description: string;
  sort_order: number;
}

export interface EtfBoardInfo {
  value: EtfBoardValue;
  label: string;
  description: string;
  sort_order: number;
  linked_industries: Array<{ value: EtfIndustryValue; label: string }>;
}

export interface EtfCategoryRow {
  code: string;
  name: string;
  fund_type: string | null;
  status: 'active' | 'delisted';
  list_date: string | null;
  last_seen_at: string | null;
  delisted_at: string | null;
  category: EtfCategoryValue | null;
  category_label: string | null;
  industry: EtfIndustryValue | null;
  industry_label: string | null;
  board: EtfBoardValue | null;
  board_label: string | null;
  exposures: EtfIndustryExposureItem[];
}

export interface EtfCategorySummary {
  total: number;
  active: number;
  delisted: number;
  /** 全部 ETF 中有非空 category 记录 / 无记录的数量。 */
  classified: number;
  unclassified: number;
  /** 在册 ETF 中已分类 / 未分类的数量（自动分类任务与页面主口径）。 */
  active_classified: number;
  active_unclassified: number;
  category_counts: Record<EtfCategoryValue, number>;
  industry_counts: Record<EtfIndustryValue, number>;
  board_counts: Record<EtfBoardValue, number>;
}

export interface EtfCategoryConfig {
  static: {
    category_file: string;
    exposure_file: string;
    category_rows: number;
    industry_theme_codes: number;
    exposure_codes: number;
    exposure_rows: number;
    multi_codes: number;
    single_codes: number;
    pending_changes: number;
    category_revision: string;
  };
  rules: {
    attack_rule_version: string;
    defense_rule_version: string;
    allweather_rule_version: string;
    core_anchor: string;
    rebalance_every: number;
    rebalance_offset: number;
    entry_every: number;
    entry_offset: number;
    hold_top: number;
    hold_buffer_rank: number;
    split_active_days: number;
    split_hot_r60: number;
    split_near_high_dd: number;
    split_high_min_bars: number;
    split_min_r60_bars: number;
    split_batch_window: number;
    split_batch_min_industries: number;
    split_industry_penalty: number;
    board_split_penalty: number;
    split_exposure_threshold: number;
    split_market_window_days: number;
    split_market_penalty_per_etf: number;
    split_market_penalty_cap: number;
  };
  board_broad_counts: Record<string, number>;
  large_broad_count: number;
}

export interface EtfCategoriesResponse {
  summary: EtfCategorySummary;
  categories: EtfCategoryInfo[];
  industries: EtfIndustryInfo[];
  boards: EtfBoardInfo[];
  rows: EtfCategoryRow[];
  total: number;
  page: number;
  page_size: number;
  config: EtfCategoryConfig;
}

export interface EtfCategoriesQuery {
  category?: EtfCategoryValue;
  industry?: EtfIndustryValue;
  board?: EtfBoardValue;
  q?: string;
  /** true 时只返回在册且尚无有效分类的 ETF。 */
  unclassified?: boolean;
  page?: number;
  page_size?: number;
}

export interface EtfIndustryExposureItem {
  industry: EtfIndustryValue;
  label: string;
  weight: number;
  is_primary: boolean;
}

export interface EtfIndustryExposureRow {
  code: string;
  name: string;
  fund_type: string | null;
  status: 'active' | 'delisted';
  primary_industry: EtfIndustryValue | null;
  primary_label: string | null;
  exposures: EtfIndustryExposureItem[];
  multi: boolean;
}

export interface EtfIndustryExposureSummary {
  total: number;
  multi: number;
  single: number;
  exposure_rows: number;
  industries_covered: number;
}

export interface EtfIndustryExposuresResponse {
  summary: EtfIndustryExposureSummary;
  rows: EtfIndustryExposureRow[];
  total: number;
  page: number;
  page_size: number;
}

export interface EtfIndustryExposuresQuery {
  q?: string;
  industry?: EtfIndustryValue;
  multi_only?: boolean;
  page?: number;
  page_size?: number;
}

export interface EtfCoverage {
  code: string;
  name: string;
  fund_type: string | null;
  status: 'active' | 'delisted';
  last_seen_at: string | null;
  delisted_at: string | null;
  daily_first: string | null;
  daily_last: string | null;
  daily_rows: number;
  shares_last: string | null;
  shares_rows: number;
}

export interface EtfCoverageSummary {
  total: number;
  active: number;
  delisted: number;
  with_daily: number;
  with_shares: number;
  daily_rows: number;
  shares_rows: number;
}

export interface EtfCoveragePageResponse {
  rows: EtfCoverage[];
  total: number;
  page: number;
  page_size: number;
  summary: EtfCoverageSummary;
}

export interface EtfCoverageQuery {
  status?: 'all' | 'daily' | 'noDaily' | 'noShares' | 'delisted';
  q?: string;
  page?: number;
  page_size?: number;
  sort_by?: 'code' | 'daily_last' | 'daily_rows' | 'shares_rows';
  sort_order?: 'asc' | 'desc';
}

export interface DailyBar {
  date: string;
  open: number | null;
  close: number | null;
  high: number | null;
  low: number | null;
  volume: number | null;
  /** 未复权收盘；成交额/AUM 优先用它。 */
  raw_close?: number | null;
  /** 成交额（亿元），volume × 价格 × 100。 */
  amount_yi?: number | null;
  /** raw=未复权价；qfq_fallback=缺 raw 时用前复权价；mixed=周/月聚合内混合。 */
  amount_basis?: 'raw' | 'qfq_fallback' | 'mixed' | null;
  /** 当日发布份额（亿份，按发布日对齐；折算日会整倍跳变）。 */
  shares_yi?: number | null;
  /** 严格早于当日的最近一期份额（T-1 口径，策略 AUM 使用）。 */
  shares_t1_yi?: number | null;
  /** 份额跳变甄别结论：split=折算/合并（口径变化），flow=真实申赎。 */
  share_event?: 'split' | 'flow' | null;
  /** 折算倍率（仅 share_event=split）。 */
  share_ratio?: number | null;
  /** T-1 份额 × 当日价格（亿元），与策略口径一致。 */
  aum_yi?: number | null;
}

export interface SharesPoint {
  date: string;
  shares_yi: number;
  /** 该日份额跳变甄别结论；split 会在份额曲线打标。 */
  event?: 'split' | 'flow' | null;
  ratio?: number | null;
}

export interface SharesResponse {
  code: string;
  rows: SharesPoint[];
}

/** 腾讯实时行情: 二级市场现价, 不是 IOPV 参考净值。pct 为小数(0.0123 = +1.23%)。 */
export interface RealtimeQuote {
  name: string | null;
  price: number | null;
  prev_close: number | null;
  open: number | null;
  high: number | null;
  low: number | null;
  change: number | null;
  pct: number | null;
  volume: number | null;
  amount_wan: number | null;
  time: string | null;
}

export interface RealtimeQuotesResponse {
  as_of: string;
  is_trading: boolean;
  quotes: Record<string, RealtimeQuote>;
}

export type KlinePeriod = 'day' | 'week' | 'month';

export interface KlineBar extends DailyBar {
  dif: number | null;
  dea: number | null;
  hist: number | null;
}

export type MacdTrend = 'rising' | 'falling' | 'flat';
export type MacdFlip = 'golden' | 'dead';
export type MacdZone = 'above' | 'below' | 'zero';

export interface MacdState {
  period: KlinePeriod;
  date: string;
  dif: number;
  dea: number;
  hist: number;
  hist_prev: number;
  trend: MacdTrend;
  flip: MacdFlip | null;
  zone: MacdZone;
}

export interface KlineResponse {
  code: string;
  period: KlinePeriod;
  bars: KlineBar[];
  state: MacdState | null;
}

export interface MacdStatesResponse {
  code: string;
  states: Record<KlinePeriod, MacdState | null>;
}

export type EtfCategoryOptionKind = 'category' | 'industry' | 'board';

export interface EtfCategoryOptionInput {
  value?: string;
  label?: string;
  description?: string;
  sort_order?: number;
  allow_industry?: boolean;
  allow_board?: boolean;
}

export interface EtfCategoryExposureInput {
  industry: EtfIndustryValue;
  weight: number;
}

export interface EtfCategoryAssociationInput {
  code: string;
  category: EtfCategoryValue;
  industry?: EtfIndustryValue | null;
  board?: EtfBoardValue | null;
  exposures?: EtfCategoryExposureInput[] | null;
}

export interface EtfCategoryAssociationResponse {
  code: string;
  category: EtfCategoryValue;
  industry: EtfIndustryValue | null;
  board: EtfBoardValue | null;
  exposures: EtfCategoryExposureInput[];
  changed: boolean;
}

export interface EtfIndustryExposureSaveResponse {
  code: string;
  changed: boolean;
  exposures: EtfCategoryExposureInput[];
}

export interface EtfBoardIndustriesResponse {
  board: EtfBoardValue;
  industries: EtfIndustryValue[];
  changed: boolean;
}

export interface EtfCategoryAgentProviderInfo {
  value: string;
  label: string;
  default_model: string;
  default_base_url: string;
}

export interface EtfCategoryAgentConfig {
  prompt_version: string;
  provider: string;
  providers: EtfCategoryAgentProviderInfo[];
  default_model: string;
  default_base_url: string;
  env_api_key_configured: boolean;
  system_prompt: string;
  task_prompts: {
    analyze: string;
    correct: string;
    optimize_exposure: string;
  };
  response_protocol: Record<string, unknown>;
}

export interface EtfCategoryAgentContext {
  active_tab?: string | null;
  filters: Record<string, unknown>;
  visible_codes: string[];
  selected_codes: string[];
}

export type EtfCategoryAgentAction =
  | 'set_classification'
  | 'set_exposures'
  | 'set_board_industries';

export interface EtfCategoryAgentChange {
  action: EtfCategoryAgentAction;
  payload: Record<string, unknown>;
  reason?: string | null;
}

export interface EtfCategoryAgentChatRequest {
  provider: string;
  api_key?: string;
  model?: string;
  base_url?: string;
  message: string;
  context: EtfCategoryAgentContext;
}

export interface EtfCategoryAgentUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  prompt_cache_hit_tokens: number;
  prompt_cache_miss_tokens: number;
}

export interface EtfCategoryAgentChatResponse {
  provider: string;
  model: string;
  reply: string;
  changes: EtfCategoryAgentChange[];
  warnings: string[];
  usage?: EtfCategoryAgentUsage;
}

export interface EtfCategoryAgentApplyResponse {
  applied: number;
  results: Array<{
    action: string;
    result: Record<string, unknown>;
    reason: string | null;
  }>;
  warnings: string[];
}

export interface EtfCategoryAgentSettings {
  provider: string;
  apiKey: string;
  model: string;
  baseUrl: string;
}
