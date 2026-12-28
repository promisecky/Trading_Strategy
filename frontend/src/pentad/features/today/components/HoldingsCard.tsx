import { Alert, Card, Empty, Space, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { ReactNode } from 'react';
import type {
  TodayAllweatherPreview,
  TodayOfficial,
  TodayOfficialSection,
  TodayPreviewPosition,
  TodaySegment,
} from '@pentad/api/types/today';
import { fmtNum, fmtPct, fmtSignedPct, fmtSignedPp, QUANTITY_COLOR, returnColor } from '@pentad/shared/format';
import { fmtMoney, fmtSignedMoney } from '@pentad/shared/money';
import { LOT_SHARES, positionTodayPnl, sizePosition, type PositionSizing } from '../positionSizing';
import SizingSummary from './SizingSummary';
import { pnlUnavailable, stateTagColor, stateText } from './allweatherView';

interface HoldingRow {
  code: string;
  name?: string | null;
  weight: number;
  close?: number | null;
  price_date?: string | null;
  stale: boolean;
  dayReturn?: number | null;
  segmentReturn?: number | null;
  contribution?: number | null;
}

function buildColumns(
  priceLabel: string,
  segmentLabel?: string,
  segmentTip?: string,
  sizingByCode?: Map<string, PositionSizing | null> | null,
): ColumnsType<HoldingRow> {
  const sizing = Boolean(sizingByCode);
  const columns: ColumnsType<HoldingRow> = [
    {
      title: '标的',
      width: sizing ? 146 : 190,
      render: (_, row) => (
        <Space size={4} wrap>
          <Typography.Text strong>{row.code}</Typography.Text>
          <Typography.Text style={{ whiteSpace: 'normal', wordBreak: 'break-all' }}>{row.name || '—'}</Typography.Text>
          {row.stale ? <Tag color="orange">陈旧</Tag> : null}
        </Space>
      ),
    },
    {
      title: sizing ? (
        <Tooltip title="权重为策略目标权重；下方实际占比 = 整手实际金额 / 仓位金额。">
          <span>权重</span>
        </Tooltip>
      ) : (
        '权重'
      ),
      dataIndex: 'weight',
      width: sizing ? 80 : 78,
      align: 'right',
      render: (value: number, row) => {
        const sized = sizingByCode?.get(row.code);
        if (!sized) return fmtPct(value, 2);
        return (
          <div style={{ lineHeight: 1.35, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
            <div>{fmtPct(value, 2)}</div>
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              实际 {fmtPct(sized.actualWeight, 2)}
            </Typography.Text>
          </div>
        );
      },
    },
    {
      title: priceLabel,
      dataIndex: 'close',
      width: sizing ? 74 : 80,
      align: 'right',
      render: (value: number | null | undefined, row) => (
        <Typography.Text type={row.stale ? 'secondary' : undefined}>{fmtNum(value, 3)}</Typography.Text>
      ),
    },
    {
      title: sizing ? (
        <Tooltip title="下方为按整手实际持仓金额估算的当日涨跌金额。">
          <span>当日涨跌</span>
        </Tooltip>
      ) : (
        '当日涨跌'
      ),
      dataIndex: 'dayReturn',
      width: sizing ? 86 : 88,
      align: 'right',
      render: (value: number | null | undefined, row) => {
        const sized = sizingByCode?.get(row.code);
        const pnl = sized
          ? positionTodayPnl(sized.actualAmount, value, row.stale)
          : null;
        return (
          <div style={{ lineHeight: 1.35, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
            <div style={{ color: row.stale ? undefined : returnColor(value) }}>
              {row.stale ? '—' : fmtSignedPct(value, 2)}
            </div>
            {pnl != null ? (
              <div style={{ fontSize: 11, color: returnColor(pnl) }}>{fmtSignedMoney(pnl)}</div>
            ) : null}
          </div>
        );
      },
    },
    {
      title: '贡献(pp)',
      dataIndex: 'contribution',
      width: sizing ? 78 : 88,
      align: 'right',
      render: (value: number | null | undefined, row) => (
        <span style={{ color: row.stale ? undefined : returnColor(value), whiteSpace: 'nowrap' }}>
          {row.stale ? '—' : fmtSignedPp(value, 2)}
        </span>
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
      width: 108,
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
  if (segmentLabel) {
    const title = segmentTip ? (
      <Tooltip title={segmentTip}>
        <span>{segmentLabel}</span>
      </Tooltip>
    ) : (
      segmentLabel
    );
    columns.splice(columns.length - 1, 0, {
      title,
      dataIndex: 'segmentReturn',
      width: sizing ? 76 : 92,
      align: 'right',
      render: (value: number | null | undefined, row) => (
        <span style={{ color: row.stale ? undefined : returnColor(value), whiteSpace: 'nowrap' }}>
          {row.stale ? '—' : fmtSignedPct(value, 2)}
        </span>
      ),
    });
  }
  return columns;
}

/**
 * 当前持仓的本段收益：组合按净值、个股按换仓日收盘到最新价；
 * 最新正式日刚换仓且无盘中预估时，新段尚未开始，返回空。
 */
function currentSegmentReturn(
  segment: TodaySegment | undefined,
  code: string,
  price: number | null | undefined,
  hasLive: boolean,
): number | null {
  if (!segment?.start_date || price == null || price === 0) return null;
  if (segment.mode === 'closed' && !hasLive) return null;
  const point = segment.by_code[code];
  const base =
    segment.mode === 'closed'
      ? point?.close_end
      : segment.mode === 'current'
        ? point?.close_start
        : null;
  if (base == null || base === 0) return null;
  return price / base - 1;
}

function portfolioSegmentReturn(
  segment: TodaySegment | undefined,
  live: TodayAllweatherPreview | null,
  official: TodayOfficialSection['data'],
): number | null {
  if (!segment?.start_date || !official) return null;
  if (segment.mode === 'closed') {
    if (!live) return null;
    const startNav = segment.portfolio_nav_end;
    if (startNav == null || startNav === 0 || live.nav == null) return null;
    return live.nav / startNav - 1;
  }
  if (segment.mode === 'current') {
    const startNav = segment.portfolio_nav_start;
    const nav = live?.nav ?? official.nav;
    if (startNav == null || startNav === 0 || nav == null) return null;
    return nav / startNav - 1;
  }
  return null;
}

function holdingRows(
  positions: TodayPreviewPosition[] | undefined,
  pnlRows: TodayAllweatherPreview['pnl'],
  segment: TodaySegment | undefined,
  hasLive: boolean,
): HoldingRow[] {
  const pnlByCode = new Map((pnlRows ?? []).map((row) => [row.code, row]));
  return (positions ?? [])
    .map((position: TodayPreviewPosition) => {
      const pnl = pnlByCode.get(position.code);
      return {
        code: position.code,
        name: position.name ?? pnl?.name,
        weight: position.weight,
        close: position.close,
        price_date: position.price_date ?? null,
        stale: Boolean(position.stale || pnl?.stale),
        dayReturn: pnl?.day_return ?? position.day_return ?? null,
        segmentReturn: currentSegmentReturn(segment, position.code, position.close, hasLive),
        contribution: pnl?.contribution ?? null,
      };
    })
    .sort((a, b) => b.weight - a.weight || a.code.localeCompare(b.code));
}

/**
 * 盘中当前实际持仓：换仓日 preview.positions 是模拟目标，当前真实持仓取
 * held_positions（旧快照兼容：用换仓前 pnl 行按当日收益漂移拼出）。
 */
function heldPositionsFromPreview(
  preview: TodayAllweatherPreview,
  official: TodayOfficial,
): TodayPreviewPosition[] | undefined {
  if (Array.isArray(preview.held_positions)) return preview.held_positions;
  if (!preview.is_rebalance) return preview.positions;
  const pnl = preview.pnl ?? [];
  if (!pnl.length) return undefined;
  const officialByCode = new Map(
    (official.positions ?? []).map((position) => [position.code, position]),
  );
  const dayReturn = pnl.reduce((sum, row) => sum + (row.contribution ?? 0), 0);
  const denominator = 1 + dayReturn;
  return pnl.map((row) => {
    const base = officialByCode.get(row.code);
    const returnValue = row.day_return ?? 0;
    return {
      code: row.code,
      name: row.name ?? base?.name,
      sleeve: row.sleeve ?? preview.state_before ?? null,
      weight:
        denominator > 0
          ? (row.weight_start * (1 + returnValue)) / denominator
          : row.weight_start,
      close: row.close_end ?? null,
      price_date: row.stale ? null : (preview.date ?? null),
      entry_date: base?.entry_date,
      day_return: returnValue,
      stale: Boolean(row.stale),
    };
  });
}

/**
 * 今日页左卡：展示当前实际持仓并随盘中快照盯市。
 * 非换仓日持仓跟随上一正式日；换仓日仍展示收盘前实际持仓，右侧单独展示模拟目标。
 */
export default function HoldingsCard({
  section,
  preview,
  segment,
  loading,
  error,
  positionAmount,
  titlePrefix = '',
  strategyTag,
  strategyNote,
}: {
  section?: TodayOfficialSection;
  preview?: TodayAllweatherPreview | null;
  segment?: TodaySegment;
  loading?: boolean;
  error?: unknown;
  /** 仓位总金额；为空时不展示金额/整手测算列。 */
  positionAmount?: number | null;
  /** 卡片标题前缀，如“纯进攻 · ”；默认空字符串。 */
  titlePrefix?: string;
  /** 标题旁策略标签（如“强制牛市”），用于区分伴生策略。 */
  strategyTag?: ReactNode;
  /** 卡片底部补充说明，用于标注策略口径而非正式信号。 */
  strategyNote?: string;
}) {
  if (error) {
    return <Alert type="error" showIcon message="当前持仓加载失败" description={String(error)} />;
  }
  const title = `${titlePrefix}当前持仓`;
  const official = section?.data;
  if (!official) {
    return (
      <Card size="small" title={title} loading={loading}>
        {loading ? null : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无正式持仓" />}
      </Card>
    );
  }

  const heldPositions = preview ? heldPositionsFromPreview(preview, official) : undefined;
  const live = preview && preview.nav != null && heldPositions !== undefined ? preview : null;
  const payload = live ?? official;
  const unavailable = pnlUnavailable(payload.pnl, live?.price_mode ?? null);
  const rows = live
    ? holdingRows(heldPositions ?? [], live.pnl, segment, true)
    : holdingRows(official.positions, official.pnl, segment, false);
  const cashWeight = live
    ? (live.held_cash_weight ?? (live.is_rebalance ? live.cash_weight_start : live.cash_weight))
    : official.cash_weight;
  const segmentReturn = unavailable ? null : portfolioSegmentReturn(segment, live, official);
  const segmentStartDate =
    segment?.mode === 'closed' ? segment.end_date : (segment?.start_date ?? null);
  const segmentEndDate = live?.date ?? segment?.end_date ?? null;
  const segmentRange =
    segmentStartDate && segmentEndDate ? `${segmentStartDate}→${segmentEndDate}` : null;
  const segmentStarted = Boolean(
    segment?.start_date && (segment.mode === 'current' || Boolean(live)),
  );
  const segmentTip = !segment?.start_date
    ? '暂无区间数据。'
    : !segmentStarted
      ? '本段尚未开始：最新正式日为换仓日，尚无后续交易日。'
      : segmentStartDate && segmentEndDate
        ? `本段收益：从 ${segmentStartDate} 收盘到 ${segmentEndDate} 最新价/收盘的组合净值收益；不是当日收益。`
        : '本段收益：从最近换仓日收盘到当前/最新收盘的组合净值收益；不是当日收益。';
  const sizingActive = positionAmount != null && positionAmount > 0;
  const sizingByCode = sizingActive
    ? new Map(rows.map((row) => [row.code, sizePosition(row.weight, row.close, positionAmount)]))
    : null;
  const positionsCount = live
    ? rows.length
    : (official.positions_count ?? official.positions?.length ?? rows.length);
  const state = live ? (live.state_before ?? live.state) : official.state;
  const dataStatus = live ? live.data_status : official.data_status;

  return (
    <Card
      size="small"
      title={
        <Space wrap size={8}>
          <Typography.Text strong>{title}</Typography.Text>
          {strategyTag}
          <Tag>持仓截至 {official.date}</Tag>
          {live ? (
            <>
              <Tag color="processing">盘中实时 · {live.date ?? '今日'}</Tag>
              {live.is_rebalance ? <Tag color="orange">换仓前实际持仓</Tag> : null}
            </>
          ) : (
            <Tag color="green">已落库</Tag>
          )}
        </Space>
      }
      extra={
        <Typography.Text type="secondary">
          {live
            ? `行情 ${live.quote_as_of ?? live.generated_at ?? '—'}`
            : `生成于 ${official.created_at ?? '—'}`}
        </Typography.Text>
      }
    >
      <Space wrap size={16} style={{ marginBottom: 10, fontSize: 12 }}>
        <span>
          状态{' '}
          <Tag color={dataStatus === 'blocked' ? 'red' : stateTagColor(state)}>
            {stateText(state)}
          </Tag>
        </span>
        <span>持仓 {positionsCount} 只</span>
        <span>现金 {fmtPct(cashWeight, 2)}</span>
        <span>净值 {fmtNum(payload.nav, 4)}</span>
        <span>
          当日收益{' '}
          <b style={{ color: unavailable ? undefined : returnColor(payload.day_return) }}>
            {unavailable ? '待行情更新' : fmtSignedPct(payload.day_return)}
          </b>
        </span>
        <Tooltip title={segmentTip}>
          <span>
            本段收益{' '}
            <b style={{ color: segmentReturn == null ? undefined : returnColor(segmentReturn) }}>
              {segmentReturn == null ? '—' : fmtSignedPct(segmentReturn)}
            </b>
            {segmentReturn != null && segmentRange ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {' '}
                {segmentRange}
              </Typography.Text>
            ) : null}
          </span>
        </Tooltip>
      </Space>
      <SizingSummary
        amount={positionAmount}
        rows={rows.map((row) => ({
          weight: row.weight,
          price: row.close,
          stale: row.stale,
          dayReturn: unavailable ? null : row.dayReturn,
        }))}
        cashWeight={cashWeight}
        showTodayPnl
      />
      <Table<HoldingRow>
        rowKey="code"
        size="small"
        pagination={false}
        columns={buildColumns(
          live ? '现价' : '收盘',
          segment?.start_date ? '本段涨跌' : undefined,
          segmentTip.replace('本段收益', '本段涨跌').replace('组合净值收益', '涨跌'),
          sizingByCode,
        )}
        dataSource={rows}
        scroll={{
          x: sizingActive
            ? segment?.start_date
              ? 646
              : 570
            : segment?.start_date
              ? 640
              : 560,
        }}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前空仓（现金 100%）" /> }}
      />
      {strategyNote ? (
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
          {strategyNote}
        </Typography.Text>
      ) : null}
      <Typography.Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
        {dataStatus === 'blocked'
          ? '该日正式记录存在数据阻断提示。'
          : live
            ? live.is_rebalance
              ? `当前实际持仓仍为 ${official.date} 收盘持仓；现价、当日涨跌、本段涨跌与贡献按 ${live.date ?? '今日'} 盘中快照实时更新，不落库；右侧为今日模拟换仓目标，收盘结算后才成为正式持仓。`
              : `持仓来自 ${official.date} 收盘正式记录；现价、当日涨跌、本段涨跌与贡献按 ${live.date ?? '今日'} 盘中快照实时更新，不落库。`
            : `当前持仓对标已落库的最新交易日（${official.date}）收盘。`}
      </Typography.Text>
    </Card>
  );
}
