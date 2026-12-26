import type { RecordsOverviewRow } from '@pentad/api/types';

export interface RangeSelection {
  startDate: string;
  endDate: string;
}

export interface RangeStats {
  startDate: string;
  endDate: string;
  /** 首尾都包含在内的交易日数。 */
  days: number;
  /** 以起始日收盘净值为基准的区间涨跌幅。 */
  strategyReturn: number | null;
  /** 以起始日沪深300收盘为基准的区间涨跌幅。 */
  hs300Return: number | null;
  /** 策略区间收益 - 沪深300 区间收益。 */
  excessReturn: number | null;
}

/** 从已加载的日级记录计算鼠标选区的区间统计；起始日/结束日缺失时返回 null。 */
export function computeRangeStats(
  rows: RecordsOverviewRow[],
  selection: RangeSelection | null,
): RangeStats | null {
  if (!selection) return null;
  const startIndex = rows.findIndex((row) => row.date === selection.startDate);
  const endIndex = rows.findIndex((row) => row.date === selection.endDate);
  if (startIndex < 0 || endIndex < 0) return null;
  const first = startIndex <= endIndex ? startIndex : endIndex;
  const last = startIndex <= endIndex ? endIndex : startIndex;
  const startRow = rows[first];
  const endRow = rows[last];
  if (!startRow || !endRow) return null;

  const strategyReturn =
    startRow.nav != null && startRow.nav > 0 && endRow.nav != null
      ? endRow.nav / startRow.nav - 1
      : null;
  const hs300Return =
    startRow.hs300_close != null &&
    startRow.hs300_close > 0 &&
    endRow.hs300_close != null
      ? endRow.hs300_close / startRow.hs300_close - 1
      : null;
  const excessReturn =
    strategyReturn != null && hs300Return != null
      ? strategyReturn - hs300Return
      : null;

  return {
    startDate: startRow.date,
    endDate: endRow.date,
    days: last - first + 1,
    strategyReturn,
    hs300Return,
    excessReturn,
  };
}
