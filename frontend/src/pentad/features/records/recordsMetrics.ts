import type { RecordsOverviewRow } from '@pentad/api/types';
import {
  NAV_SERIES_OPTIONS,
  type NavSeriesKey,
  type NavSeriesVisibility,
} from './recordsChartOption';

export interface NavSeriesMetrics {
  key: NavSeriesKey;
  label: string;
  color: string;
  /** 以区间首个有效净值为基准的累计收益。 */
  cumulative: number | null;
  /** 区间内净值相对历史峰值的最大回撤（≤0）。 */
  maxDrawdown: number | null;
  /** 按日收益年化：均值 ÷ 样本标准差 × √252，无风险利率按 0。 */
  sharpe: number | null;
  /** 区间年化收益 ÷ 最大回撤绝对值。 */
  calmar: number | null;
  /** 本曲线区间累计收益 − 沪深300 区间累计收益；沪深300 自身为 null。 */
  excess: number | null;
}

interface SeriesCoreMetrics {
  cumulative: number | null;
  maxDrawdown: number | null;
  sharpe: number | null;
  calmar: number | null;
}

function isValidValue(value: number | null | undefined): value is number {
  return value != null && Number.isFinite(value) && value > 0;
}

/** 按曲线取等长日度序列：净值序列用净值，沪深300 用收盘价（比值口径一致）。 */
function seriesValues(rows: RecordsOverviewRow[], key: NavSeriesKey): Array<number | null> {
  switch (key) {
    case 'allweather':
      return rows.map((row) => (isValidValue(row.nav) ? row.nav : null));
    case 'pure_attack':
      return rows.map((row) => (isValidValue(row.pure_attack_nav) ? row.pure_attack_nav : null));
    case 'pure_defense':
      return rows.map((row) => (isValidValue(row.pure_defense_nav) ? row.pure_defense_nav : null));
    case 'attack_cash':
      return rows.map((row) => (isValidValue(row.attack_cash_nav) ? row.attack_cash_nav : null));
    case 'hs300':
      return rows.map((row) => (isValidValue(row.hs300_close) ? row.hs300_close : null));
  }
}

function computeCoreMetrics(values: Array<number | null>): SeriesCoreMetrics {
  let firstIndex = -1;
  let lastIndex = -1;
  for (let index = 0; index < values.length; index += 1) {
    if (values[index] == null) continue;
    if (firstIndex < 0) firstIndex = index;
    lastIndex = index;
  }
  if (firstIndex < 0 || lastIndex < 0) {
    return { cumulative: null, maxDrawdown: null, sharpe: null, calmar: null };
  }

  const firstValue = values[firstIndex];
  const lastValue = values[lastIndex];
  const cumulative =
    firstValue != null && lastValue != null && firstValue > 0
      ? lastValue / firstValue - 1
      : null;

  let peak = 0;
  let maxDrawdown = 0;
  for (let index = firstIndex; index <= lastIndex; index += 1) {
    const value = values[index];
    if (value == null) continue;
    peak = Math.max(peak, value);
    if (peak > 0) maxDrawdown = Math.min(maxDrawdown, value / peak - 1);
  }

  const dailyReturns: number[] = [];
  for (let index = firstIndex + 1; index <= lastIndex; index += 1) {
    const previous = values[index - 1];
    const current = values[index];
    if (previous == null || current == null) continue;
    dailyReturns.push(current / previous - 1);
  }
  const meanDaily = dailyReturns.length
    ? dailyReturns.reduce((sum, value) => sum + value, 0) / dailyReturns.length
    : null;
  const dailyStd =
    meanDaily == null || dailyReturns.length < 2
      ? null
      : Math.sqrt(
          dailyReturns.reduce((sum, value) => sum + (value - meanDaily) ** 2, 0) /
            (dailyReturns.length - 1),
        );
  const sharpe =
    meanDaily != null && dailyStd != null && dailyStd > 0
      ? (meanDaily / dailyStd) * Math.sqrt(252)
      : null;

  const periods = lastIndex - firstIndex;
  const annualized =
    cumulative != null && periods > 0 && 1 + cumulative > 0
      ? Math.pow(1 + cumulative, 252 / periods) - 1
      : null;
  const calmar =
    annualized != null && maxDrawdown < 0 ? annualized / Math.abs(maxDrawdown) : null;

  return { cumulative, maxDrawdown, sharpe, calmar };
}

/**
 * 计算当前勾选的曲线区间指标，按开关顺序返回（每行一条曲线）。
 * 相对沪深300 始终以完整 rows 里的沪深300序列为基准，即使基准本身未勾选。
 */
export function computeVisibleNavMetrics(
  rows: RecordsOverviewRow[],
  visibility: NavSeriesVisibility,
): NavSeriesMetrics[] {
  if (!rows.length) return [];
  const benchmark = computeCoreMetrics(seriesValues(rows, 'hs300'));
  return NAV_SERIES_OPTIONS.filter((option) => visibility[option.key]).map((option) => {
    const core =
      option.key === 'hs300' ? benchmark : computeCoreMetrics(seriesValues(rows, option.key));
    const excess =
      option.key !== 'hs300' &&
      core.cumulative != null &&
      benchmark.cumulative != null
        ? core.cumulative - benchmark.cumulative
        : null;
    return {
      key: option.key,
      label: option.label,
      color: option.color,
      cumulative: core.cumulative,
      maxDrawdown: core.maxDrawdown,
      sharpe: core.sharpe,
      calmar: core.calmar,
      excess,
    };
  });
}
