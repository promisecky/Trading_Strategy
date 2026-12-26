/** 数据字典 · 交易日历：trade_calendar 的月/年视图。 */

export interface CalendarMeta {
  today: string;
  first: string | null;
  last: string | null;
  days: number;
  latest_trading_day: string | null;
}

export interface CalendarMonthDay {
  date: string;
  /** 0=周一 … 6=周日 */
  weekday: number;
  trading_day: boolean;
  future: boolean;
  /** S6.4.0 轮动日资格（i%6==4，仅交易日） */
  is_rebalance: boolean;
  /** S6.4.0 偶数允许日资格（i%2==0，仅交易日） */
  is_entry: boolean;
}

export interface CalendarMonthSummary {
  trading_days: number;
}

export interface CalendarMonth {
  month: string;
  year: number;
  month_number: number;
  days: CalendarMonthDay[];
  summary: CalendarMonthSummary;
  today: string;
}

export interface CalendarYearMonth {
  month: string;
  month_number: number;
  trading_days: number;
}

export interface CalendarYear {
  year: number;
  days: CalendarMonthDay[];
  months: CalendarYearMonth[];
  summary: CalendarMonthSummary;
  today: string;
}
