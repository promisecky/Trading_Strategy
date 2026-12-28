import { Space, Tooltip, Typography } from 'antd';
import { fmtMoney, fmtSignedMoney } from '@pentad/shared/money';
import {
  fmtPct,
  fmtSignedPct,
  QUANTITY_COLOR,
  returnColor,
} from '@pentad/shared/format';
import { summarizeSizing, type SizingInput } from '../positionSizing';

export default function SizingSummary({
  amount,
  rows,
  cashWeight,
  showTodayPnl = false,
}: {
  amount?: number | null;
  rows: SizingInput[];
  cashWeight?: number | null;
  /** 当前持仓卡传 true；历史换仓模拟不计算今日盈亏。 */
  showTodayPnl?: boolean;
}) {
  if (amount == null || !Number.isFinite(amount) || amount <= 0) return null;
  const summary = summarizeSizing(rows, amount, cashWeight, showTodayPnl);
  return (
    <div
      style={{
        marginBottom: 10,
        padding: '8px 10px',
        border: '1px solid var(--pentad-border)',
        borderRadius: 6,
        background: 'var(--pentad-table-head)',
      }}
    >
      <Space wrap size={16} style={{ fontSize: 12 }}>
        <span>
          仓位金额{' '}
          <b style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtMoney(amount)}</b>
        </span>
        <span>
          持仓实际{' '}
          <b style={{ color: QUANTITY_COLOR, fontVariantNumeric: 'tabular-nums' }}>
            {fmtMoney(summary.investedAmount)}
          </b>
        </span>
        {summary.todayPnl != null ? (
          <Tooltip title="按整手实际持仓金额与当日涨跌估算（现价相对昨收），余留现金按 0 收益；与策略净值当日收益可能因整手取整略有差异。">
            <span>
              今日盈亏{' '}
              <b
                style={{
                  color: returnColor(summary.todayPnl),
                  fontVariantNumeric: 'tabular-nums',
                }}
              >
                {fmtSignedMoney(summary.todayPnl)}
              </b>
              {summary.todayPnlWeight != null ? (
                <Typography.Text type="secondary">
                  （{fmtSignedPct(summary.todayPnlWeight, 2)}）
                </Typography.Text>
              ) : null}
            </span>
          </Tooltip>
        ) : null}
        <span>
          余留现金{' '}
          <b style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtMoney(summary.remainingCash)}</b>
          {summary.remainingCashWeight != null ? (
            <Typography.Text type="secondary">（{fmtPct(summary.remainingCashWeight, 2)}）</Typography.Text>
          ) : null}
        </span>
        {summary.targetCashAmount != null ? (
          <Typography.Text type="secondary">
            目标现金 {fmtMoney(summary.targetCashAmount)}
            {summary.roundingCash != null ? ` · 整手余留 ${fmtMoney(summary.roundingCash)}` : ''}
          </Typography.Text>
        ) : null}
      </Space>
      {summary.missingPriceCount > 0 ? (
        <Typography.Text type="warning" style={{ display: 'block', marginTop: 4, fontSize: 12 }}>
          {summary.missingPriceCount} 只标的缺少价格，整手与余留现金无法完整汇总。
        </Typography.Text>
      ) : null}
      {summary.missingReturnCount > 0 ? (
        <Typography.Text type="warning" style={{ display: 'block', marginTop: 4, fontSize: 12 }}>
          {summary.missingReturnCount} 只标的缺少当日涨跌或行情陈旧，今日金额盈亏无法完整汇总。
        </Typography.Text>
      ) : summary.stalePriceCount > 0 && summary.missingPriceCount === 0 ? (
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 4, fontSize: 12 }}>
          含 {summary.stalePriceCount} 只陈旧价，按最新可得价测算。
        </Typography.Text>
      ) : null}
    </div>
  );
}
