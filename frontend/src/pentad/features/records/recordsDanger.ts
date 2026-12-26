import type { RecordsOverviewRow } from '@pentad/api/types';
import { chartRegimeOf } from './recordsChartOption';

/** 相邻熊市段之间非熊市间隔不超过该交易日数时，合并为同一次熊市观察区间。 */
export const DANGER_MERGE_GAP_DAYS = 5;

export interface DangerEpisode {
  startDate: string;
  endDate: string;
  startIndex: number;
  endIndex: number;
  /** 合并后区间跨度（含短暂非熊市间隔）的交易日数。 */
  days: number;
  /** 区间内实际判熊的交易日数。 */
  bearDays: number;
  /** 合并前的连续熊市段数；未合并时为 1。 */
  segments: number;
  /** 区间内沪深300收盘价的最大回撤；没有可比收盘时为 null。 */
  hs300Drawdown: number | null;
  /** 所选区间起点落在本段危险区间内部，实际时长可能更长。 */
  partialStart: boolean;
  /** 截止最新记录时仍处于危险状态。 */
  ongoing: boolean;
}

/**
 * 找出执行口径下判熊的区间，并合并间隔不超过 maxGapDays 个交易日的相邻熊市段。
 *
 * 合并只用于走势图展示与熊市明细分组，不改变每日 `regime` 或引擎状态；
 * 合并后的区间跨度包含短暂的非熊市间隔，实际熊市天数记录在 `bearDays`。
 */
export function findDangerEpisodes(
  rows: RecordsOverviewRow[],
  maxGapDays: number = DANGER_MERGE_GAP_DAYS,
): DangerEpisode[] {
  const runs: Array<{ startIndex: number; endIndex: number }> = [];
  let start: number | null = null;
  for (let index = 0; index < rows.length; index += 1) {
    const danger = chartRegimeOf(rows[index]) === 'danger';
    if (danger && start == null) start = index;
    if (!danger && start != null) {
      runs.push({ startIndex: start, endIndex: index - 1 });
      start = null;
    }
  }
  if (start != null) runs.push({ startIndex: start, endIndex: rows.length - 1 });

  const merged: Array<{ startIndex: number; endIndex: number; bearDays: number; segments: number }> =
    [];
  for (const run of runs) {
    const previous = merged[merged.length - 1];
    const gap = previous ? run.startIndex - previous.endIndex - 1 : Number.POSITIVE_INFINITY;
    if (previous && gap <= Math.max(0, maxGapDays)) {
      previous.endIndex = run.endIndex;
      previous.bearDays += run.endIndex - run.startIndex + 1;
      previous.segments += 1;
    } else {
      merged.push({
        startIndex: run.startIndex,
        endIndex: run.endIndex,
        bearDays: run.endIndex - run.startIndex + 1,
        segments: 1,
      });
    }
  }

  const out: DangerEpisode[] = [];
  for (const episode of merged) {
    const { startIndex, endIndex } = episode;
    let peak: number | null = null;
    let worst = 0;
    let hasClose = false;
    for (let index = startIndex; index <= endIndex; index += 1) {
      const close = rows[index]?.hs300_close;
      if (close == null || !Number.isFinite(close)) continue;
      hasClose = true;
      peak = peak == null ? close : Math.max(peak, close);
      worst = Math.min(worst, close / peak - 1);
    }
    out.push({
      startDate: rows[startIndex].date,
      endDate: rows[endIndex].date,
      startIndex,
      endIndex,
      days: endIndex - startIndex + 1,
      bearDays: episode.bearDays,
      segments: episode.segments,
      hs300Drawdown: hasClose ? worst : null,
      partialStart: startIndex === 0,
      ongoing: endIndex === rows.length - 1,
    });
  }
  return out;
}
