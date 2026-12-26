import type {
  TodayAllweatherPreview,
  TodayOfficial,
  TodayPreviewTrade,
  TodaySegment,
} from '@pentad/api/types/today';
import { classifyTrade } from './allweatherView';

export type MergedAction = '买入' | '卖出' | '加仓' | '减仓' | '再平衡' | '持有';

/**
 * 同一只 ETF 在每个时序下只保留一行：
 * 开盘前权重来自收益归因，收盘/目标权重来自持仓，动作来自成交账本。
 */
export interface MergedRow {
  code: string;
  name?: string | null;
  weightStart?: number | null;
  weightEnd?: number | null;
  dayReturn?: number | null;
  contribution?: number | null;
  close?: number | null;
  priceDate?: string | null;
  stale?: boolean;
  action: MergedAction;
  deltaWeight?: number | null;
  segmentReturn?: number | null;
}

function actionOf(trade: TodayPreviewTrade): MergedAction {
  if (classifyTrade(trade).smallRebalance) return '再平衡';
  if (trade.action === 'buy') return trade.prev_weight > 0.005 ? '加仓' : '买入';
  return trade.target_weight > 0.005 ? '减仓' : '卖出';
}

export function buildMergedRows(
  payload: TodayAllweatherPreview | TodayOfficial,
  segment?: TodaySegment,
  options: { isRebalance?: boolean; segmentReturns?: boolean } = {},
): MergedRow[] {
  const positions = payload.positions ?? [];
  const pnl = payload.pnl ?? [];
  const trades = payload.trades ?? [];
  const positionByCode = new Map(positions.map((position) => [position.code, position]));
  const tradeByCode = new Map(trades.map((trade) => [trade.code, trade]));
  const pnlCodes = new Set(pnl.map((row) => row.code));
  const soldWeight = positions.length > 0 ? 0 : null;
  const segmentReturn = (code: string) =>
    options.segmentReturns ? (segment?.by_code[code]?.return ?? null) : null;

  const rows: MergedRow[] = pnl.map((row) => {
    const position = positionByCode.get(row.code);
    const trade = tradeByCode.get(row.code);
    return {
      code: row.code,
      name: position?.name ?? row.name,
      weightStart: row.weight_start,
      weightEnd: position ? position.weight : soldWeight,
      dayReturn: row.day_return,
      contribution: row.contribution,
      close: position?.close ?? row.close_end ?? null,
      priceDate: position?.price_date ?? null,
      stale: Boolean(position?.stale ?? row.stale),
      action: trade ? actionOf(trade) : '持有',
      deltaWeight: trade?.delta_weight ?? null,
      segmentReturn: segmentReturn(row.code),
    };
  });

  for (const position of positions) {
    if (pnlCodes.has(position.code)) continue;
    const trade = tradeByCode.get(position.code);
    rows.push({
      code: position.code,
      name: position.name,
      weightStart: trade?.prev_weight ?? position.weight_start ?? 0,
      weightEnd: position.weight,
      dayReturn: null,
      contribution: null,
      close: position.close,
      priceDate: position.price_date,
      stale: Boolean(position.stale),
      action: trade ? actionOf(trade) : '买入',
      deltaWeight: trade?.delta_weight ?? null,
      segmentReturn: segmentReturn(position.code),
    });
  }

  const seq = new Map(trades.map((trade) => [trade.code, trade.seq]));
  rows.sort((a, b) => {
    const seqA = seq.get(a.code);
    const seqB = seq.get(b.code);
    if (options.isRebalance && seqA != null && seqB != null) return seqA - seqB;
    if (options.isRebalance && (seqA != null || seqB != null)) return seqA != null ? -1 : 1;
    return (b.weightEnd ?? 0) - (a.weightEnd ?? 0) || a.code.localeCompare(b.code);
  });
  return rows;
}

export function commonPriceDate(rows: MergedRow[]): string | null {
  const dates = new Set(rows.map((row) => row.priceDate).filter((value): value is string => Boolean(value)));
  return dates.size === 1 ? [...dates][0] : null;
}
