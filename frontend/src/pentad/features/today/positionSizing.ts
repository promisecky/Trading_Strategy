/** 仓位金额测算：按目标权重分配金额，并按 A 股 ETF 整手规则向下取整。 */

/** 1 手 = 100 份；下单数量必须是 100 份的整数倍。 */
export const LOT_SHARES = 100;

export interface SizingInput {
  weight?: number | null;
  price?: number | null;
  stale?: boolean | null;
  /** 当日涨跌（小数，如 0.01 表示 +1%）；仅当前持仓传入，历史换仓不传。 */
  dayReturn?: number | null;
}

export interface PositionSizing {
  /** 目标权重 × 仓位总金额。 */
  targetAmount: number | null;
  /** 按整手向下取整后的手数（1 手 = 100 份）。缺价时为空。 */
  lots: number | null;
  /** 整手份数。 */
  shares: number | null;
  /** 实际占用金额 = 份数 × 价格。 */
  actualAmount: number | null;
  /** 实际占比 = 实际占用金额 / 仓位总金额。 */
  actualWeight: number | null;
  /** 目标金额与实际金额之差（不足 1 手的余留）。 */
  roundingRemainder: number | null;
}

export interface SizingSummary {
  totalAmount: number;
  /** 全部有价标的都完成整手计算时的持仓实际金额；缺价时为 null。 */
  investedAmount: number | null;
  /** 总金额 - 持仓实际金额，包含目标现金与整手取整余留。 */
  remainingCash: number | null;
  remainingCashWeight: number | null;
  targetCashAmount: number | null;
  /** 余留现金中超出目标现金的部分（整手取整余留）。 */
  roundingCash: number | null;
  missingPriceCount: number;
  stalePriceCount: number;
  /** 当日金额盈亏；仅在传入 dayReturn 且全部有价标的可计算时非空。 */
  todayPnl: number | null;
  /** 当日金额盈亏 / 仓位总金额（余留现金按 0 收益）。 */
  todayPnlWeight: number | null;
  missingReturnCount: number;
}

function zeroSizing(): PositionSizing {
  return {
    targetAmount: 0,
    lots: 0,
    shares: 0,
    actualAmount: 0,
    actualWeight: 0,
    roundingRemainder: 0,
  };
}

export function sizePosition(
  weight: number | null | undefined,
  price: number | null | undefined,
  totalAmount: number | null | undefined,
): PositionSizing | null {
  if (totalAmount == null || !Number.isFinite(totalAmount) || totalAmount <= 0) return null;
  if (weight == null || !Number.isFinite(weight) || weight < 0) return null;
  if (weight <= 0) return zeroSizing();

  const targetAmount = totalAmount * weight;
  if (price == null || !Number.isFinite(price) || price <= 0) {
    return {
      targetAmount,
      lots: null,
      shares: null,
      actualAmount: null,
      actualWeight: null,
      roundingRemainder: null,
    };
  }

  const lotCost = price * LOT_SHARES;
  // 容差只用于抵消浮点误差，避免刚好整手时被向下少算 1 手。
  const lots = Math.floor(targetAmount / lotCost + 1e-9);
  const shares = lots * LOT_SHARES;
  const actualAmount = shares * price;
  return {
    targetAmount,
    lots,
    shares,
    actualAmount,
    actualWeight: actualAmount / totalAmount,
    roundingRemainder: Math.max(0, targetAmount - actualAmount),
  };
}

/** 单只标的当日金额盈亏：day_return = 现价 / 昨收 - 1，实际金额按现价计。 */
export function positionTodayPnl(
  actualAmount: number | null | undefined,
  dayReturn: number | null | undefined,
  stale?: boolean | null,
): number | null {
  if (stale) return null;
  if (actualAmount == null || !Number.isFinite(actualAmount)) return null;
  if (dayReturn == null || !Number.isFinite(dayReturn) || 1 + dayReturn <= 0) return null;
  return (actualAmount * dayReturn) / (1 + dayReturn);
}

export function summarizeSizing(
  rows: SizingInput[],
  totalAmount: number,
  cashWeight?: number | null,
  includeTodayPnl?: boolean,
): SizingSummary {
  let invested = 0;
  let missingPriceCount = 0;
  let stalePriceCount = 0;
  let complete = true;
  const returnsProvided = includeTodayPnl ?? rows.some((row) => 'dayReturn' in row);
  let pnl = 0;
  let missingReturnCount = 0;
  let returnsComplete = true;

  for (const row of rows) {
    const weight = row.weight ?? 0;
    const sized = sizePosition(weight, row.price, totalAmount);
    if (!sized) continue;
    if (weight > 0 && sized.actualAmount == null) {
      missingPriceCount += 1;
      complete = false;
      returnsComplete = false;
      continue;
    }
    if (weight > 0 && row.stale) stalePriceCount += 1;
    if (sized.actualAmount != null) {
      invested += sized.actualAmount;
      if (returnsProvided && weight > 0) {
        const rowPnl = positionTodayPnl(sized.actualAmount, row.dayReturn, row.stale);
        if (rowPnl == null) {
          missingReturnCount += 1;
          returnsComplete = false;
        } else {
          pnl += rowPnl;
        }
      }
    }
  }

  const investedAmount = complete ? invested : null;
  const remainingCash = complete ? Math.max(0, totalAmount - invested) : null;
  const remainingCashWeight =
    remainingCash != null && totalAmount > 0 ? remainingCash / totalAmount : null;
  const targetCashAmount =
    cashWeight != null && Number.isFinite(cashWeight)
      ? Math.max(0, totalAmount * cashWeight)
      : null;
  const roundingCash =
    remainingCash != null && targetCashAmount != null
      ? Math.max(0, remainingCash - targetCashAmount)
      : null;
  const todayPnl = returnsProvided && complete && returnsComplete ? pnl : null;
  const todayPnlWeight =
    todayPnl != null && totalAmount > 0 ? todayPnl / totalAmount : null;

  return {
    totalAmount,
    investedAmount,
    remainingCash,
    remainingCashWeight,
    targetCashAmount,
    roundingCash,
    missingPriceCount,
    stalePriceCount,
    todayPnl,
    todayPnlWeight,
    missingReturnCount,
  };
}
