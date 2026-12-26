import { Card, Empty, Grid, Space, Table, Tabs, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMemo } from 'react';
import type { RecordsOverviewRow, RecordsPnlRow, RecordsStrategy } from '@pentad/api/types';
import { compareByName, fmtNum, fmtSignedPct, fmtSignedPp, returnColor } from '@pentad/shared/format';

const STATE_LABEL: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };
const REGIME_LABEL: Record<string, string> = { bull: '牛市', bear: '熊市' };

interface SegmentDay {
  row: RecordsOverviewRow;
  segmentReturn: number | null;
  segmentDrawdown: number | null;
}

interface SegmentEtfContribution {
  code: string;
  name: string | null;
  weightStart: number;
  periodReturn: number | null;
  contribution: number;
}

interface SegmentRow {
  key: string;
  startDate: string;
  endDate: string;
  state: string;
  regime: string | null;
  navStart: number;
  navEnd: number;
  segmentReturn: number;
  maxDrawdown: number;
  days: SegmentDay[];
  contributors: SegmentEtfContribution[];
  contributionTotal: number;
  positions: number;
  reason: string | null;
  reasonText: string | null;
  ongoing: boolean;
  brandNew: boolean;
  /** 窗口起点不是换仓日时，首段从窗口首日算起，标记为区间起点。 */
  partialStart: boolean;
}

interface ContributionItem {
  code: string;
  name: string | null;
  contribution: number;
}

function ContributionList({
  items,
  max = 2,
}: {
  items: ContributionItem[];
  max?: number;
}) {
  if (items.length === 0) return <Typography.Text type="secondary">—</Typography.Text>;
  const visible = items.slice(0, max);
  const tooltip = (
    <div style={{ fontSize: 11, lineHeight: 1.7 }}>
      {items.map((item) => (
        <div key={item.code} style={{ display: 'flex', gap: 12, justifyContent: 'space-between' }}>
          <span>
            {item.name ?? item.code} <span style={{ opacity: 0.6 }}>{item.code}</span>
          </span>
          <span style={{ color: returnColor(item.contribution) }}>{fmtSignedPp(item.contribution)}</span>
        </div>
      ))}
    </div>
  );
  return (
    <Tooltip title={tooltip}>
      <Space direction="vertical" size={0} style={{ fontSize: 11, lineHeight: 1.5, cursor: 'default' }}>
        {visible.map((item) => (
          <span key={item.code}>
            <span style={{ color: 'var(--pentad-muted)' }}>{item.code}</span>{' '}
            <span style={{ color: returnColor(item.contribution) }}>{fmtSignedPp(item.contribution)}</span>
          </span>
        ))}
        {items.length > max && (
          <span style={{ color: 'var(--pentad-muted)' }}>+{items.length - max} 只</span>
        )}
      </Space>
    </Tooltip>
  );
}

/** 区间日期：同一年内只显示一次年份，结束日期用 MM-DD，避免两行日期和悬空的箭头。 */
function SegmentDateRange({
  start,
  end,
  brandNew,
  ongoing,
  days,
  partialStart = false,
  compact = false,
}: {
  start: string;
  end: string;
  brandNew: boolean;
  ongoing: boolean;
  days: number;
  partialStart?: boolean;
  compact?: boolean;
}) {
  const sameYear = start.slice(0, 4) === end.slice(0, 4);
  const endLabel = compact && sameYear ? end.slice(5) : end;
  const duration = partialStart
    ? days > 0
      ? `区间起点 · ${days} 个交易日`
      : '区间起点'
    : brandNew
      ? '刚建仓'
      : ongoing
        ? '进行中'
        : `${days} 个交易日`;
  return (
    <div style={{ minWidth: 0 }}>
      <div
        title={`${start} → ${end}`}
        style={{ display: 'flex', alignItems: 'baseline', gap: 5, whiteSpace: 'nowrap' }}
      >
        <Typography.Text strong style={{ fontSize: compact ? 12 : 13 }}>
          {start}
        </Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 11 }}>
          →
        </Typography.Text>
        <Typography.Text style={{ fontSize: compact ? 12 : 13 }}>{endLabel}</Typography.Text>
      </div>
      <Typography.Text
        type="secondary"
        style={{ display: 'block', marginTop: 1, fontSize: 11, lineHeight: 1.4 }}
      >
        {duration}
      </Typography.Text>
    </div>
  );
}

/** 换仓区间主表：直接展示本段全部持仓的名称、区间涨跌和贡献，不让用户再展开才能归因。 */
function SegmentEtfList({ items }: { items: SegmentEtfContribution[] }) {
  if (items.length === 0) {
    return <Typography.Text type="secondary">空仓，无 ETF 贡献</Typography.Text>;
  }
  return (
    <div style={{ display: 'grid', gap: 2, fontSize: 11, lineHeight: 1.35 }}>
      {items.map((item) => (
        <div
          key={item.code}
          style={{
            display: 'grid',
            gridTemplateColumns: 'minmax(0, 1fr) 50px 54px',
            gap: 8,
            alignItems: 'baseline',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, minWidth: 0 }}>
            <span
              title={item.name ?? item.code}
              style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
            >
              {item.name ?? item.code}
            </span>
            <span style={{ flex: 'none', fontSize: 10, color: 'var(--pentad-faint)' }}>{item.code}</span>
          </div>
          <span style={{ textAlign: 'right', color: returnColor(item.periodReturn) }}>
            {item.periodReturn == null ? '—' : fmtSignedPct(item.periodReturn)}
          </span>
          <span style={{ textAlign: 'right', color: returnColor(item.contribution) }}>
            {fmtSignedPp(item.contribution)}
          </span>
        </div>
      ))}
    </div>
  );
}

/** 每个 ETF 在区间内的真实涨跌与每日贡献累加。 */
function buildEtfContributions(days: SegmentDay[]): SegmentEtfContribution[] {
  const byCode = new Map<
    string,
    {
      code: string;
      name: string | null;
      weightStart: number;
      closeStart: number | null;
      closeEnd: number | null;
      contribution: number;
    }
  >();
  for (const day of days) {
    for (const row of day.row.pnl ?? []) {
      const current = byCode.get(row.code);
      if (current) {
        current.name = current.name ?? row.name;
        current.closeEnd = row.close_end ?? current.closeEnd;
        current.contribution += row.contribution;
      } else {
        byCode.set(row.code, {
          code: row.code,
          name: row.name,
          weightStart: row.weight_start,
          closeStart: row.close_start,
          closeEnd: row.close_end,
          contribution: row.contribution,
        });
      }
    }
  }
  return [...byCode.values()]
    .map((row) => ({
      code: row.code,
      name: row.name,
      weightStart: row.weightStart,
      periodReturn:
        row.closeStart != null && row.closeEnd != null && row.closeStart !== 0
          ? row.closeEnd / row.closeStart - 1
          : null,
      contribution: row.contribution,
    }))
    .sort(compareByName);
}

function pnlItems(pnl: RecordsPnlRow[] | undefined): ContributionItem[] {
  return [...(pnl ?? [])]
    .sort(compareByName)
    .map((row) => ({ code: row.code, name: row.name, contribution: row.contribution }));
}

function stateTag(state: string | null | undefined) {
  if (!state) return <Tag>—</Tag>;
  const color = state === 'attack' ? 'red' : state === 'defense' ? 'orange' : 'default';
  return <Tag color={color}>{STATE_LABEL[state] ?? state}</Tag>;
}

function regimeTag(regime: string | null | undefined) {
  if (!regime) return <Tag>—</Tag>;
  return <Tag color={regime === 'bull' ? 'red' : 'green'}>{REGIME_LABEL[regime] ?? regime}</Tag>;
}

function drawdownFromPrices(rows: RecordsOverviewRow[]): number[] {
  let peak: number | null = null;
  return rows.map((row) => {
    peak = peak == null ? row.nav : Math.max(peak, row.nav);
    return row.nav / peak - 1;
  });
}

function buildSegments(rows: RecordsOverviewRow[]): SegmentRow[] {
  if (!rows.length) return [];
  const rebalanceIndexes = rows
    .map((row, index) => (row.is_rebalance ? index : -1))
    .filter((index) => index >= 0);

  const buildSegment = (
    startIndex: number,
    endIndex: number,
    partialStart: boolean,
    ongoing: boolean,
  ): SegmentRow => {
    const start = rows[startIndex];
    const end = rows[endIndex];
    const rawDays = rows.slice(startIndex + 1, endIndex + 1);
    const drawdowns = drawdownFromPrices([start, ...rawDays]);
    const dayRows: SegmentDay[] = rawDays.map((row, index) => ({
      row,
      segmentReturn: start.nav ? row.nav / start.nav - 1 : null,
      segmentDrawdown: drawdowns[index + 1] ?? null,
    }));
    const contributors = buildEtfContributions(dayRows);
    const segmentReturn = start.nav ? end.nav / start.nav - 1 : 0;
    const reasonText = partialStart
      ? rebalanceIndexes.length
        ? '区间起点（上次换仓在区间外）'
        : '区间起点（区间内没有换仓）'
      : start.reason_text;
    return {
      key: `${start.date}-${end.date}`,
      startDate: start.date,
      endDate: end.date,
      state: start.state,
      regime: start.regime,
      navStart: start.nav,
      navEnd: end.nav,
      segmentReturn,
      maxDrawdown: Math.min(...drawdowns, 0),
      days: dayRows,
      contributors,
      contributionTotal: contributors.reduce((sum, row) => sum + row.contribution, 0),
      positions: end.positions_count ?? start.positions_count,
      reason: partialStart ? 'partial_start' : start.reason,
      reasonText,
      ongoing,
      brandNew: rawDays.length === 0,
      partialStart,
    };
  };

  const segments: SegmentRow[] = [];
  const firstRebalance = rebalanceIndexes[0];
  if (firstRebalance === undefined) {
    // 区间内没有任何换仓：整段按窗口起点展示，方便查看这段区间的持仓与贡献。
    segments.push(buildSegment(0, rows.length - 1, true, true));
  } else if (firstRebalance > 0) {
    // 窗口首日到首个换仓日之间的不完整区间；不补这段会看起来像少了几天。
    segments.push(buildSegment(0, firstRebalance, true, false));
  }
  rebalanceIndexes.forEach((startIndex, position) => {
    const nextIndex = rebalanceIndexes[position + 1] ?? rows.length - 1;
    segments.push(
      buildSegment(startIndex, nextIndex, false, position === rebalanceIndexes.length - 1),
    );
  });
  return segments.reverse();
}

const dayColumns: ColumnsType<SegmentDay> = [
  { title: '日期', width: 108, render: (_, day) => day.row.date },
  { title: '状态', width: 76, render: (_, day) => stateTag(day.row.state) },
  {
    title: '当日收益',
    width: 92,
    align: 'right',
    render: (_, day) => (
      <span style={{ color: returnColor(day.row.day_return) }}>{fmtSignedPct(day.row.day_return)}</span>
    ),
  },
  {
    title: '段内累计',
    width: 92,
    align: 'right',
    render: (_, day) => (
      <span style={{ color: returnColor(day.segmentReturn) }}>{fmtSignedPct(day.segmentReturn)}</span>
    ),
  },
  {
    title: '段内回撤',
    width: 92,
    align: 'right',
    render: (_, day) => (
      <span style={{ color: 'var(--pentad-down)' }}>{fmtSignedPct(day.segmentDrawdown)}</span>
    ),
  },
  { title: '持仓', dataIndex: ['row', 'positions_count'], width: 68, align: 'right' },
  {
    title: '主要贡献',
    width: 146,
    render: (_, day) => <ContributionList items={pnlItems(day.row.pnl)} />,
  },
];

/** 记录下方的换仓区间聚合；只读 overview 序列，点击展开看日度账本。 */
const STRATEGY_TABS: Array<{ key: RecordsStrategy; label: string }> = [
  { key: 'allweather', label: '全天候策略' },
  { key: 'pure_attack', label: '纯进攻策略' },
  { key: 'pure_defense', label: '纯防守策略' },
  { key: 'attack_cash', label: '牛攻熊空策略' },
];

export default function RecordsSegmentsCard({
  rows,
  strategy = 'allweather',
  onStrategyChange,
  loading = false,
  onDayClick,
}: {
  rows: RecordsOverviewRow[];
  strategy?: RecordsStrategy;
  onStrategyChange?: (strategy: RecordsStrategy) => void;
  loading?: boolean;
  onDayClick: (date: string) => void;
}) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const segments = useMemo(() => buildSegments(rows), [rows]);

  const columns: ColumnsType<SegmentRow> = [
    {
      title: '区间',
      width: 180,
      render: (_, row) => (
        <SegmentDateRange
          start={row.startDate}
          end={row.endDate}
          brandNew={row.brandNew}
          ongoing={row.ongoing}
          days={row.days.length}
          partialStart={row.partialStart}
        />
      ),
    },
    { title: '状态', width: 76, render: (_, row) => stateTag(row.state) },
    { title: '宏观', width: 76, render: (_, row) => regimeTag(row.regime) },
    {
      title: '净值',
      width: 138,
      align: 'right',
      render: (_, row) => (
        <span style={{ fontSize: 12 }}>
          {fmtNum(row.navStart, 4)} → {fmtNum(row.navEnd, 4)}
        </span>
      ),
    },
    {
      title: '段收益',
      width: 88,
      align: 'right',
      render: (_, row) =>
        row.brandNew ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : (
          <span style={{ color: returnColor(row.segmentReturn) }}>{fmtSignedPct(row.segmentReturn)}</span>
        ),
    },
    {
      title: (
        <Tooltip title="列出本段内所有有贡献的 ETF：名称、区间涨跌、贡献；按绝对贡献排序。区间涨跌按首日盘前收盘 → 末日收盘，贡献为每日贡献累加。">
          <span>区间持仓与贡献</span>
        </Tooltip>
      ),
      width: 360,
      render: (_, row) => <SegmentEtfList items={row.contributors} />,
    },
    {
      title: '最大回撤',
      width: 90,
      align: 'right',
      render: (_, row) =>
        row.brandNew ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : (
          <span style={{ color: 'var(--pentad-down)' }}>{fmtSignedPct(row.maxDrawdown)}</span>
        ),
    },
    { title: '持仓', dataIndex: 'positions', width: 64, align: 'right' },
    {
      title: '换仓原因',
      ellipsis: true,
      render: (_, row) => (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {row.reasonText ?? row.reason ?? '—'}
        </Typography.Text>
      ),
    },
  ];

  const mobileColumns: ColumnsType<SegmentRow> = [
    {
      title: '区间',
      render: (_, row) => (
        <div style={{ lineHeight: 1.4, minWidth: 0 }}>
          <SegmentDateRange
            start={row.startDate}
            end={row.endDate}
            brandNew={row.brandNew}
            ongoing={row.ongoing}
            days={row.days.length}
            partialStart={row.partialStart}
            compact
          />
          <Space size={4} wrap style={{ marginTop: 3 }}>
            {stateTag(row.state)}
            {regimeTag(row.regime)}
          </Space>
        </div>
      ),
    },
    {
      title: '段收益',
      width: 74,
      align: 'right',
      render: (_, row) =>
        row.brandNew ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : (
          <span style={{ color: returnColor(row.segmentReturn) }}>{fmtSignedPct(row.segmentReturn)}</span>
        ),
    },
    {
      title: '回撤',
      width: 68,
      align: 'right',
      render: (_, row) =>
        row.brandNew ? (
          <Typography.Text type="secondary">—</Typography.Text>
        ) : (
          <span style={{ color: 'var(--pentad-down)' }}>{fmtSignedPct(row.maxDrawdown)}</span>
        ),
    },
  ];

  return (
    <Card
      size="small"
      title="换仓区间"
      extra={
        isMobile ? undefined : (
          <Typography.Text type="secondary">每次换仓一段；展开查看日度账本与 ETF 贡献</Typography.Text>
        )
      }
    >
      <Tabs
        size="small"
        activeKey={strategy}
        onChange={(key) => onStrategyChange?.(key as RecordsStrategy)}
        items={STRATEGY_TABS}
        style={{ marginBottom: 4 }}
      />
      <Table<SegmentRow>
        size="small"
        rowKey="key"
        columns={isMobile ? mobileColumns : columns}
        dataSource={segments}
        loading={loading}
        pagination={{
          defaultPageSize: isMobile ? 8 : 10,
          simple: isMobile,
          showSizeChanger: !isMobile,
          pageSizeOptions: ['10', '20', '50'],
        }}
        sticky
        scroll={isMobile ? undefined : { x: 1390 }}
        locale={{ emptyText: loading ? '加载中…' : '该区间暂无换仓记录' }}
        expandable={{
          expandRowByClick: true,
          expandedRowRender: (segment) => (
            <Space direction="vertical" size={8} style={{ width: '100%' }}>
              <Space wrap size={12} style={{ fontSize: 12 }}>
                <Typography.Link onClick={() => onDayClick(segment.startDate)}>
                  {segment.partialStart ? '查看区间起点' : '查看建仓日'} {segment.startDate}
                </Typography.Link>
                <Typography.Text type="secondary">
                  本段 {segment.brandNew ? '0' : segment.days.length} 个交易日
                </Typography.Text>
                {!segment.brandNew && (
                  <>
                    <Typography.Text type="secondary">
                      段内回撤 {fmtSignedPct(segment.maxDrawdown)}
                    </Typography.Text>
                    <Typography.Text type="secondary">
                      贡献合计 {fmtSignedPp(segment.contributionTotal)}
                    </Typography.Text>
                  </>
                )}
              </Space>
              {segment.days.length === 0 ? (
                <Empty description="本段刚建仓，尚无日度记录" />
              ) : (
                <Table<SegmentDay>
                  size="small"
                  rowKey={(day) => day.row.date}
                  columns={dayColumns}
                  dataSource={segment.days}
                  pagination={false}
                  scroll={{ x: 780 }}
                  onRow={(day) => ({
                    onClick: () => onDayClick(day.row.date),
                    style: { cursor: 'pointer' },
                  })}
                  locale={{ emptyText: '本段暂无日度记录' }}
                />
              )}
              {isMobile && segment.contributors.length > 0 && (
                <div>
                  <Typography.Text strong style={{ fontSize: 12 }}>
                    本段持仓与贡献
                  </Typography.Text>
                  <SegmentEtfList items={segment.contributors} />
                </div>
              )}
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                日度行点击可查看当日持仓、单 ETF 涨跌与贡献；段收益按起点净值到终点净值计算。
                {isMobile
                  ? ' 本段全部持仓的区间涨跌与贡献见上方列表。'
                  : ' 本段全部持仓的区间涨跌与贡献见上方「区间持仓与贡献」。'}
              </Typography.Text>
            </Space>
          ),
        }}
      />
    </Card>
  );
}
