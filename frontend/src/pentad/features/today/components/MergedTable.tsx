import { Empty, Grid, Space, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  fmtNum,
  fmtPct,
  fmtSignedPct,
  fmtSignedPp,
  QUANTITY_COLOR,
  returnColor,
} from '@pentad/shared/format';
import { fmtMoney } from '@pentad/shared/money';
import { LOT_SHARES, sizePosition } from '../positionSizing';
import SizingSummary from './SizingSummary';
import { commonPriceDate, type MergedAction, type MergedRow } from './mergedRows';

const ACTION_COLOR: Record<MergedAction, string> = {
  买入: 'red',
  卖出: 'green',
  加仓: 'red',
  减仓: 'green',
  再平衡: 'blue',
  持有: 'default',
};

function weightText(row: MergedRow, isRebalance: boolean): string {
  if (isRebalance) return `${fmtPct(row.weightStart, 2)} → ${fmtPct(row.weightEnd, 2)}`;
  return fmtPct(row.weightEnd ?? row.weightStart, 2);
}

function returnText(value: number | null | undefined, unavailable: boolean, stale?: boolean): string {
  if (unavailable || stale) return '—';
  return fmtSignedPct(value, 2);
}

function contributionText(value: number | null | undefined, unavailable: boolean, stale?: boolean): string {
  if (unavailable || stale) return '—';
  return fmtSignedPp(value, 2);
}

export default function MergedTable({
  rows,
  isRebalance = false,
  showAction = false,
  showSegment = false,
  segmentLabel = '本段涨跌',
  blocked = false,
  unavailable = false,
  priceLabel = '收盘',
  dayLabel = '当日涨跌',
  positionsCount,
  cashWeight,
  cashWeightStart,
  contributionSum,
  dayReturn,
  turnover,
  positionAmount,
}: {
  rows: MergedRow[];
  isRebalance?: boolean;
  showAction?: boolean;
  showSegment?: boolean;
  segmentLabel?: string;
  blocked?: boolean;
  unavailable?: boolean;
  priceLabel?: string;
  dayLabel?: string;
  positionsCount?: number | null;
  cashWeight?: number | null;
  cashWeightStart?: number | null;
  contributionSum?: number | null;
  dayReturn?: number | null;
  turnover?: number | null;
  /** 仓位总金额；为空时不展示金额/整手测算列。 */
  positionAmount?: number | null;
}) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const priceDate = commonPriceDate(rows);
  const holdings =
    positionsCount ?? rows.filter((row) => (row.weightEnd ?? 0) > 0).length;
  const cashChanged =
    cashWeight != null &&
    cashWeightStart != null &&
    Math.abs(cashWeightStart - cashWeight) > 0.0005;

  let empty = '暂无持仓与收益明细';
  if (blocked) empty = '数据阻断，无法展示持仓与收益';
  else if ((cashWeight ?? 0) >= 0.999) empty = '空仓（现金 100%）';

  const sizingActive = positionAmount != null && positionAmount > 0;
  const sizingWeight = (row: MergedRow): number | null =>
    isRebalance ? (row.weightEnd ?? 0) : (row.weightEnd ?? row.weightStart ?? null);
  const sizingByCode = sizingActive
    ? new Map(
        rows.map((row) => [
          row.code,
          sizePosition(sizingWeight(row), row.close, positionAmount),
        ]),
      )
    : null;
  const sizingRows = rows.map((row) => ({
    weight: sizingWeight(row),
    price: row.close,
    stale: row.stale,
  }));

  const actionTag = (row: MergedRow) => <Tag color={ACTION_COLOR[row.action]}>{row.action}</Tag>;

  const sizing = Boolean(sizingByCode);
  const columns: ColumnsType<MergedRow> = [
    {
      title: '标的',
      width: sizing ? 150 : 210,
      render: (_, row) => (
        <Space size={4} wrap>
          {showAction ? actionTag(row) : null}
          <Typography.Text strong>{row.code}</Typography.Text>
          <Typography.Text style={{ whiteSpace: 'normal', wordBreak: 'break-all' }}>{row.name || '—'}</Typography.Text>
          {row.stale ? <Tag color="orange">陈旧</Tag> : null}
        </Space>
      ),
    },
    {
      title: isRebalance ? '开盘前 → 目标' : '权重',
      width: sizing ? (isRebalance ? 132 : 78) : isRebalance ? 156 : 86,
      align: 'right',
      render: (_, row) => {
        const sized = sizingByCode?.get(row.code);
        return (
          <div style={{ lineHeight: 1.35, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
            <div>{weightText(row, isRebalance)}</div>
            {sized ? (
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                实际 {fmtPct(sized.actualWeight, 2)}
              </Typography.Text>
            ) : null}
          </div>
        );
      },
    },
    {
      title: dayLabel,
      width: sizing ? 86 : 100,
      align: 'right',
      render: (_, row) => (
        <span
          style={{
            whiteSpace: 'nowrap',
            color: unavailable || row.stale ? undefined : returnColor(row.dayReturn),
          }}
        >
          {returnText(row.dayReturn, unavailable, row.stale)}
        </span>
      ),
    },
    {
      title: (
        <Tooltip title="该 ETF 对组合当日收益的贡献，权重 × 涨跌；所有贡献相加等于组合当日收益。">
          <span>贡献(pp)</span>
        </Tooltip>
      ),
      width: sizing ? 74 : 92,
      align: 'right',
      render: (_, row) => (
        <span
          style={{
            whiteSpace: 'nowrap',
            color: unavailable || row.stale ? undefined : returnColor(row.contribution),
          }}
        >
          {contributionText(row.contribution, unavailable, row.stale)}
        </span>
      ),
    },
    {
      title: (
        <Tooltip title={priceDate ? `${priceLabel}日 ${priceDate}` : '各行价格日不同，陈旧行单独标记。'}>
          <span>{priceLabel}</span>
        </Tooltip>
      ),
      width: sizing ? 70 : 86,
      align: 'right',
      render: (_, row) => (
        <Tooltip title={row.priceDate && row.priceDate !== priceDate ? `价格日 ${row.priceDate}` : undefined}>
          <span style={{ whiteSpace: 'nowrap' }}>{fmtNum(row.close, 3)}</span>
        </Tooltip>
      ),
    },
  ];

  if (sizingByCode) {
    columns.splice(2, 0, {
      title: (
        <Tooltip title={`整手按 1 手 = ${LOT_SHARES} 份向下取整；实际金额 = 份数 × 价格，悬停可看目标金额。`}>
          <span>整手 / 金额</span>
        </Tooltip>
      ),
      width: 122,
      align: 'right',
      render: (_, row) => {
        const sized = sizingByCode.get(row.code);
        if (!sized) return '—';
        if (sized.lots == null || sized.shares == null) {
          return (
            <Tooltip title="缺少价格，无法计算整手">
              <span>—</span>
            </Tooltip>
          );
        }
        const title = `目标金额 ${fmtMoney(sized.targetAmount)} · ${sized.shares.toLocaleString('zh-CN')} 份`;
        return (
          <Tooltip title={title}>
            <div style={{ lineHeight: 1.35, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
              <div style={{ color: QUANTITY_COLOR }}>{`${sized.lots.toLocaleString('zh-CN')} 手`}</div>
              <div>{fmtMoney(sized.actualAmount)}</div>
            </div>
          </Tooltip>
        );
      },
    });
  }

  if (showSegment) {
    columns.push({
      title: (
        <Tooltip title={`${segmentLabel}：从区间起点到区间终点的涨跌；不是当日收益。`}>
          <span>{segmentLabel}</span>
        </Tooltip>
      ),
      width: sizing ? 76 : 100,
      align: 'right',
      render: (_, row) => (
        <span style={{ color: returnColor(row.segmentReturn) }}>
          {row.segmentReturn == null ? '—' : fmtSignedPct(row.segmentReturn)}
        </span>
      ),
    });
  }

  const mobileColumns: ColumnsType<MergedRow> = [
    {
      title: '标的',
      render: (_, row) => (
        <div style={{ lineHeight: 1.35, minWidth: 0 }}>
          <Space size={4} wrap>
            <Typography.Text strong>{row.code}</Typography.Text>
            <Typography.Text>{row.name || '—'}</Typography.Text>
            {row.stale ? <Tag color="orange">陈旧</Tag> : null}
          </Space>
          <Space size={4} wrap style={{ marginTop: 2 }}>
            {showAction ? actionTag(row) : null}
            {showSegment ? (
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                {segmentLabel} {row.segmentReturn == null ? '—' : fmtSignedPct(row.segmentReturn)}
              </Typography.Text>
            ) : null}
            {row.priceDate && row.priceDate !== priceDate ? (
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                价格日 {row.priceDate}
              </Typography.Text>
            ) : null}
          </Space>
          {sizingByCode ? (
            (() => {
              const sized = sizingByCode.get(row.code);
              if (!sized) return null;
              return (
                <Typography.Text
                  type="secondary"
                  style={{ display: 'block', marginTop: 2, fontSize: 11, whiteSpace: 'normal' }}
                >
                  目标 {fmtMoney(sized.targetAmount)} → 实际 {fmtMoney(sized.actualAmount)} ·{' '}
                  {sized.lots == null ? '—' : `${sized.lots.toLocaleString('zh-CN')} 手`} · 占比{' '}
                  {fmtPct(sized.actualWeight, 2)}
                </Typography.Text>
              );
            })()
          ) : null}
        </div>
      ),
    },
    {
      title: '权重',
      width: 66,
      align: 'right',
      render: (_, row) =>
        isRebalance ? (
          <span style={{ whiteSpace: 'nowrap', fontSize: 12 }}>
            {fmtPct(row.weightStart, 2)}
            <br />→ {fmtPct(row.weightEnd, 2)}
          </span>
        ) : (
          <span style={{ whiteSpace: 'nowrap', fontSize: 12 }}>{weightText(row, false)}</span>
        ),
    },
    {
      title: dayLabel === '当日涨跌' ? '当日' : '换仓日',
      width: 66,
      align: 'right',
      render: (_, row) => (
        <span
          style={{
            whiteSpace: 'nowrap',
            fontSize: 12,
            color: unavailable || row.stale ? undefined : returnColor(row.dayReturn),
          }}
        >
          {returnText(row.dayReturn, unavailable, row.stale)}
        </span>
      ),
    },
    {
      title: '贡献',
      width: 66,
      align: 'right',
      render: (_, row) => (
        <span
          style={{
            whiteSpace: 'nowrap',
            fontSize: 12,
            color: unavailable || row.stale ? undefined : returnColor(row.contribution),
          }}
        >
          {contributionText(row.contribution, unavailable, row.stale)}
        </span>
      ),
    },
  ];

  return (
    <div>
      <SizingSummary amount={positionAmount} rows={sizingRows} cashWeight={cashWeight} />
      <Table<MergedRow>
        rowKey="code"
        size="small"
        pagination={false}
        dataSource={rows}
        tableLayout={isMobile ? 'fixed' : undefined}
        scroll={
          isMobile
            ? undefined
            : {
                x: sizingActive
                  ? isRebalance
                    ? 634
                    : showSegment
                      ? 634
                      : 558
                  : isRebalance
                    ? 800
                    : 640,
              }
        }
        columns={isMobile ? mobileColumns : columns}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={empty} /> }}
      />
      <Typography.Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
        {blocked ? (
          '数据阻断，暂不展示现金与收益。'
        ) : (
          <>
            {holdings} 只
            {cashWeight != null ? ` · 现金 ${fmtPct(cashWeight, 2)}` : ''}
            {cashChanged ? `（开盘前 ${fmtPct(cashWeightStart, 2)}）` : ''}
            {rows.length > 0
              ? unavailable
                ? ' · 组合当日收益 待行情更新'
                : ` · 组合当日收益 ${fmtSignedPct(dayReturn, 2)} = 合计贡献 ${fmtSignedPp(
                    contributionSum,
                    2,
                  )}`
              : ''}
            {turnover != null ? ` · 单边换手 ${fmtPct(turnover, 2)}` : ''}
          </>
        )}
      </Typography.Text>
    </div>
  );
}
