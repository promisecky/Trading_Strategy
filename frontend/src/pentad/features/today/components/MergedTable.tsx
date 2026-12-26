import { Empty, Grid, Space, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  fmtNum,
  fmtPct,
  fmtSignedPct,
  fmtSignedPp,
  returnColor,
} from '@pentad/shared/format';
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

  const actionTag = (row: MergedRow) => <Tag color={ACTION_COLOR[row.action]}>{row.action}</Tag>;

  const columns: ColumnsType<MergedRow> = [
    {
      title: '标的',
      width: 210,
      render: (_, row) => (
        <Space size={4} wrap>
          <Typography.Text strong>{row.code}</Typography.Text>
          <Typography.Text ellipsis style={{ maxWidth: 120 }}>
            {row.name || '—'}
          </Typography.Text>
          {row.stale ? <Tag color="orange">陈旧</Tag> : null}
        </Space>
      ),
    },
    {
      title: isRebalance ? '开盘前 → 目标' : '权重',
      width: isRebalance ? 156 : 86,
      align: 'right',
      render: (_, row) => <span style={{ whiteSpace: 'nowrap' }}>{weightText(row, isRebalance)}</span>,
    },
    {
      title: dayLabel,
      width: 100,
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
      width: 92,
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
      width: 86,
      align: 'right',
      render: (_, row) => (
        <Tooltip title={row.priceDate && row.priceDate !== priceDate ? `价格日 ${row.priceDate}` : undefined}>
          <span style={{ whiteSpace: 'nowrap' }}>{fmtNum(row.close, 3)}</span>
        </Tooltip>
      ),
    },
  ];

  if (showSegment) {
    columns.push({
      title: (
        <Tooltip title={`${segmentLabel}：从区间起点到区间终点的涨跌；不是当日收益。`}>
          <span>{segmentLabel}</span>
        </Tooltip>
      ),
      width: 100,
      align: 'right',
      render: (_, row) => (
        <span style={{ color: returnColor(row.segmentReturn) }}>
          {row.segmentReturn == null ? '—' : fmtSignedPct(row.segmentReturn)}
        </span>
      ),
    });
  }

  if (showAction) {
    columns.push({
      title: '动作',
      width: 86,
      render: (_, row) => actionTag(row),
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
      <Table<MergedRow>
        rowKey="code"
        size="small"
        pagination={false}
        dataSource={rows}
        tableLayout={isMobile ? 'fixed' : undefined}
        scroll={isMobile ? undefined : { x: isRebalance ? 800 : 640 }}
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
