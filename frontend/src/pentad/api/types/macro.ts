export type MacroRegime = 'danger' | 'sentiment' | 'recovery' | 'normal';

/** 宏观总览：沪深300 K线 + MA250 + breadth60，不包含持仓/交易。 */
export interface MacroHistoryPoint {
  date: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  ma250: number | null;
  breadth60: number | null;
  threshold: number;
  risk: boolean;
  ret1_valid: number | null;
  ret1_up: number | null;
  ret1_down: number | null;
  ret1_flat: number | null;
  ret1_up_ratio: number | null;
  /** 10日均上涨ETF占比（ret1_up_ratio 的10日均值，至少5期）。 */
  up_ratio_ma10?: number | null;
  ret1_down_ratio: number | null;
  ret1_flat_ratio: number | null;
  median_ret1: number | null;
  /** 沪深300 20日已实现年化波动率（原始事实）。 */
  hs300_vol20?: number | null;
  /** 行业/主题 ETF 20日规模加权份额增长率（原始事实）。 */
  theme_share_growth20?: number | null;
  /** 客观拆分事实：当日拆分事件数/ETF 数、滚动20日拆分ETF数。 */
  split_event_count?: number | null;
  split_etf_count?: number | null;
  split_event_count_20d?: number | null;
  split_etf_count_20d?: number | null;
  split_ratio_max_20d?: number | null;
  /** 后端唯一判定的四象限状态；旧 payload 可能没有。 */
  regime?: MacroRegime | null;
  /** 盘中临时日线：仅用于把今日最新值画进历史图，不是收盘事实。 */
  intraday?: boolean;
}

export interface MacroBreadthEtf {
  code: string;
  name: string | null;
  /** themes.theme_of 的细分主题。 */
  theme: string;
  /** 热力图使用的粗主题分组。 */
  group: string;
  close: number;
  ma60: number;
  deviation: number;
  above: boolean;
  ret1: number | null;
  ret5: number | null;
  ret20: number | null;
  /** 近 5 日成交额代理(亿元)。 */
  amount_yi: number | null;
  /** 最新份额 × 收盘价(亿元)。 */
  aum_yi: number | null;
}

export interface MacroBreadthTheme {
  theme: string;
  valid: number;
  above: number;
  ratio: number | null;
  median_deviation: number | null;
  median_ret5: number | null;
}

export interface MacroBreadthSnapshot {
  date: string;
  value: number | null;
  computed_value: number | null;
  threshold: number;
  valid: number;
  above: number;
  below: number;
  ret1_valid: number;
  ret1_up: number;
  ret1_down: number;
  ret1_flat: number;
  ret1_up_ratio: number | null;
  ret1_down_ratio: number | null;
  ret1_flat_ratio: number | null;
  median_ret1: number | null;
  ret5_up_ratio: number | null;
  ret20_up_ratio: number | null;
  median_ret5: number | null;
  median_ret20: number | null;
  etfs: MacroBreadthEtf[];
  themes: MacroBreadthTheme[];
}

export interface MacroIntradayPoint {
  ts: string;
  /** HH:MM，给今日走势图用。 */
  time: string;
  breadth60: number | null;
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
  theme_share_growth20?: number | null;
}

export type MacroLiveSummary = Omit<MacroIntraday, 'points'>;

export interface MacroIntraday {
  trade_date: string;
  /** 实时阈值对应的上一收盘日。 */
  as_of: string | null;
  quote_as_of: string | null;
  live: boolean;
  is_trading: boolean;
  /** trade_calendar 判定的交易日（节假日为 false）。 */
  is_trading_day?: boolean;
  /** 9:15 前/非交易日回退展示上一交易日盘中走势。 */
  is_previous: boolean;
  threshold: number;
  /** 服务端请求时刻与采样时钟。 */
  server_now_ms?: number;
  sample_interval_sec?: number;
  last_sample_at_ms?: number | null;
  next_sample_at_ms?: number | null;
  /** 当前处于可采样窗口（含 15:00–15:05 收盘采样）。 */
  sampling_active?: boolean;
  breadth60: number | null;
  above: number;
  below: number;
  valid: number;
  missing: number;
  up: number;
  down: number;
  flat: number;
  median_pct: number | null;
  hs300: { price: number | null; pct: number | null } | null;
  /** 沪深300 20日已实现年化波动率（盘中估算 / 收盘正式事实）。 */
  hs300_vol20?: number | null;
  /** 行业/主题 ETF 20日规模加权份额增长率原始事实。 */
  theme_share_growth20?: number | null;
  /** 今日盘中合成的临时日线；非交易/无采样时为 null。 */
  provisional?: MacroHistoryPoint | null;
  points: MacroIntradayPoint[];
}

/** 数据字典 · 宏观事实分页（只读 fact_macro_daily）。 */
export interface MacroDailyRow {
  signal_date: string;
  hs300_close: number | null;
  hs300_ma250: number | null;
  hs300_below_ma250: number | null;
  breadth60: number | null;
  breadth_threshold: number;
  risk_condition: number | null;
  ret1_valid: number | null;
  ret1_up: number | null;
  ret1_down: number | null;
  ret1_flat: number | null;
  ret1_up_ratio: number | null;
  ret1_down_ratio: number | null;
  ret1_flat_ratio: number | null;
  median_ret1: number | null;
  /** 10日均上涨ETF占比（ret1_up_ratio 的10日均值，至少5期）。 */
  up_ratio_ma10: number | null;
  /** 沪深300 20日已实现年化波动率（原始事实）。 */
  hs300_vol20: number | null;
  /** 行业/主题 ETF 20日规模加权总份额增长率（原始事实；策略层再算过热分位与乘数）。 */
  theme_share_growth20: number | null;
  /** 客观拆分事实（fact_macro_split_daily）：当日拆分与滚动20日拆分。 */
  split_event_count?: number | null;
  split_etf_count?: number | null;
  split_event_count_20d?: number | null;
  split_etf_count_20d?: number | null;
  split_ratio_max_20d?: number | null;
  split_events?: MacroSplitEvent[];
  generated_at: string | null;
  regime: MacroRegime | null;
}

export interface MacroSplitEvent {
  code: string;
  name: string | null;
  ratio: number;
}

export interface MacroDailyCoverage {
  rows: number;
  first_date: string | null;
  last_date: string | null;
  latest_generated_at: string | null;
  latest_daily_date: string | null;
  stale: boolean;
}

export interface MacroDailyPage {
  page: number;
  page_size: number;
  total: number;
  rows: MacroDailyRow[];
  coverage: MacroDailyCoverage;
}

export interface MacroHistoryResponse {
  rows: MacroHistoryPoint[];
}
