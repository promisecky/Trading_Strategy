/** 运维 · 每日排名（L4 事实 ranking_daily）的分页查询与覆盖观测。 */

export type RankingStrategy = 'attack' | 'defense';

/** 策略分单个因子: 原始值 → 当日全市场截面分位([-1,1]) → 权重 → 贡献。 */
export interface CoreFactor {
  key: string;
  label: string;
  /** pct=百分比 / num=纯数值 / days=天数 / count=只数 */
  kind: 'pct' | 'num' | 'days' | 'count';
  value: number | null;
  /** 惩罚行没有截面分位与权重(不是加权项), 命中才出现。 */
  z: number | null;
  weight: number | null;
  contrib: number;
  /** 可选说明，例如行业拆分降权的触发原因。 */
  note?: string | null;
}

export interface DefenseScoreParts {
  down_capture: number;
  down_excess: number;
  beta: number;
  vol: number;
  dd120: number;
}

export interface DefenseCandidate {
  rank: number;
  code: string;
  name: string | null;
  theme: string;
  score: number;
  prev_rank?: number | null;
  corr_with?: string | null;
  score_parts?: DefenseScoreParts;
  last_pct?: number | null;
  down_capture: number;
  down_excess: number;
  beta: number;
  vol: number;
  dd120: number;
  amount_yi: number;
  corr_max: number;
  selected: boolean;
  status: string;
  status_kind?: 'selected' | 'ma60_below' | 'top3_full' | 'corr' | 'candidate' | string;
  ma60_ok?: boolean;
}

export interface RankingRow {
  rank: number;
  code: string;
  name: string | null;
  score: number | null;
  status: string | null;
  in_pool: number;
  shares_through: string | null;
  qfq_revision: string | null;
  rule_version: string;
  generated_at: string | null;
}

export interface RankingCoverage {
  /** ok=有排名；empty=已计算但候选为空；failed=计算失败；null=旧库无运行槽位。 */
  status?: 'ok' | 'empty' | 'failed' | null;
  generated_at: string | null;
  qfq_revision: string | null;
  shares_through: string | null;
  rule_versions: string[];
  /** 当日候选池规模（rank 非空）。 */
  pool_size?: number | null;
  /** 计算当日有 K 线的标的总数。 */
  universe?: number | null;
  duration_ms?: number | null;
  error?: string | null;
  /** attack 截面秩最低样本；不足时所有因子中性 0。 */
  min_sample?: number | null;
  /** rank=正常截面分；neutral=样本不足，策略分全部为 0。 */
  score_basis?: 'rank' | 'neutral' | null;
}

export interface RankingPage {
  strategy: RankingStrategy;
  date: string | null;
  page: number;
  page_size: number;
  total: number;
  rows: RankingRow[];
  latest_date: string | null;
  coverage?: RankingCoverage;
}

export interface RankingDay {
  signal_date: string;
  rows: number;
  best: number | null;
  worst: number | null;
  generated_at: string | null;
}

export interface RankingDays {
  strategy: RankingStrategy;
  total: number;
  limit: number;
  offset: number;
  days: RankingDay[];
}

export interface RankingLatestDay {
  signal_date: string;
  rows: number;
  status?: 'ok' | 'empty' | 'failed' | null;
  universe?: number | null;
  duration_ms?: number | null;
  error?: string | null;
  generated_at: string | null;
  qfq_revision: string | null;
  shares_through: string | null;
  rule_versions: string[];
}

export interface RankingMeta {
  strategy: RankingStrategy;
  rows: number;
  days: number;
  first_date: string | null;
  last_date: string | null;
  expected_days: number;
  /** 完全没有运行记录的交易日（未计算）。 */
  missing_days: number;
  /** 已计算但候选为空的交易日（有效结果）。 */
  empty_days: number;
  /** 计算失败的交易日（有运行记录但不可用）。 */
  failed_days: number;
  latest_daily_date: string | null;
  stale: boolean;
  latest_day: RankingLatestDay | null;
}


/** 每个交易日、每种策略一行的运行槽位（含空候选/失败）。 */
export interface RankingRunRow {
  signal_date: string;
  status: 'ok' | 'empty' | 'failed';
  rows_total: number;
  universe: number | null;
  shares_through: string | null;
  qfq_revision: string | null;
  rule_version: string;
  data_through: string | null;
  duration_ms: number | null;
  error: string | null;
  generated_at: string | null;
}

export interface RankingRunPage {
  strategy: RankingStrategy;
  page: number;
  page_size: number;
  total: number;
  rows: RankingRunRow[];
}


export interface RankingMarketSplitFact {
  fact_date: string;
  window_days: number;
  split_etf_count_20d: number;
  split_event_count_20d: number;
  split_ratio_sum_20d: number;
  split_ratio_max_20d: number | null;
  penalty: number;
}

export interface RankingSplitHit {
  kind: 'industry' | 'board' | string;
  label: string;
  industry?: string | null;
  industry_label?: string | null;
  board?: string | null;
  board_label?: string | null;
  hit_industries?: string[];
  hit_industry_labels?: string[];
  event_dates: string[];
  active_from?: string | null;
  active_until?: string | null;
  remaining_days?: number | null;
  exposure?: number | null;
  penalty: number;
  note?: string | null;
}

export interface RankingSplitStatus {
  status: 'active' | 'bear_cleared' | 'none';
  bear_market: boolean;
  penalty: number;
  hit: RankingSplitHit | null;
  would_be_hit: RankingSplitHit | null;
}

export interface RankingSplitDayIndustry {
  industry: string;
  label: string;
  event_dates: string[];
  active_from: string | null;
  active_until: string | null;
  remaining_days: number | null;
  penalty: number;
}

export interface RankingSplitDayBoard {
  board: string;
  label: string;
  hit_industries: string[];
  hit_industry_labels: string[];
  linked_industries: string[];
  event_dates: string[];
  active_from: string | null;
  active_until: string | null;
  remaining_days: number | null;
  penalty: number;
}

export interface RankingSplitRiskDay {
  day: string | null;
  bear_market: boolean;
  active_industries: RankingSplitDayIndustry[];
  active_boards: RankingSplitDayBoard[];
  would_be_industries: RankingSplitDayIndustry[];
  would_be_boards: RankingSplitDayBoard[];
}

export interface RankingFactorDetail {
  stage_text?: string | null;
  core_factors?: CoreFactor[] | null;
  split_risk?: RankingSplitStatus | null;
  market_split?: RankingMarketSplitFact | null;
  industry?: string | null;
  industry_label?: string | null;
  board?: string | null;
  board_label?: string | null;
  split_kind?: 'industry' | 'board' | null;
  split_industry?: string | null;
  split_industry_label?: string | null;
  split_exposure?: number | null;
  split_penalty?: number | null;
}

/** 某日展开行所需的紧凑因子明细；defense 的 detail 是候选指标对象。 */
export interface RankingFactors {
  strategy: RankingStrategy;
  date: string;
  scored?: number | null;
  details: Record<string, RankingFactorDetail | DefenseCandidate>;
  split_risk_day?: RankingSplitRiskDay | null;
  market_split?: RankingMarketSplitFact | null;
}
