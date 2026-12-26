import { Alert, Button, Card, Grid, Input, Space, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { ReactNode } from 'react';
import { useMemo, useState } from 'react';
import { fmtNum, fmtSignedPct, returnColor } from '@pentad/shared/format';

export interface RankingRowBase {
  rank: number | null;
  code: string;
  name: string | null;
  score: number | null;
  pct: number | null;
  /** 最近调仓日 → 最近交易日的区间涨跌；与当日涨跌同时展示。 */
  segmentPct?: number | null;
  status: string;
  /** 前一交易日排名；与 currentRank 组成「昨日 → 今日」。 */
  prevRank?: number | null;
  currentRank?: number | null;
  /** 当前账本持仓；用于状态标签/高亮。 */
  isHeld?: boolean;
  theme?: string | null;
}

export interface RankingHeldChip {
  code: string;
  name?: string | null;
  rank?: number | null;
  nodeRank?: number | null;
  weight?: number | null;
  tone?: string;
  searchable?: boolean;
}

export interface RankingMove {
  code: string;
  name?: string | null;
  extra?: string | null;
}

export interface RankingPreview {
  buy: RankingMove[];
  sell: RankingMove[];
  note?: ReactNode;
}

interface Props<T extends RankingRowBase> {
  title: ReactNode;
  tags?: ReactNode;
  meta: ReactNode;
  rows: T[];
  totalLabel: string;
  scoreLabel: string;
  rankTone: (row: T) => string;
  /** 传入时在当日涨跌后增加区间涨跌列。 */
  segmentLabel?: string;
  /** 不传则不显示「状态」列；今日数据页只展示排名事实。 */
  renderStatus?: (row: T) => ReactNode;
  extraColumns?: ColumnsType<T>;
  /** 不传则不显示当前持仓 chips。 */
  held?: RankingHeldChip[];
  heldLabel?: string;
  heldEmpty?: ReactNode;
  /** 不传则不显示「下一节点预览」。 */
  preview?: RankingPreview;
  /** 昨日排名快照完整可用；true 时 prevRank 为空表示昨日未入池。 */
  prevRankAvailable?: boolean;
  loading?: boolean;
  error?: unknown;
  errorTitle: string;
  footer?: ReactNode;
  progress?: ReactNode;
  expandedRowRender?: (row: T) => ReactNode;
  rowClassName?: (row: T) => string;
  emptyText?: string;
}

function shortName(name?: string | null, max = 10): string {
  if (!name) return '';
  return name.length > max ? `${name.slice(0, max)}…` : name;
}

function comparePct<T extends RankingRowBase>(a: T, b: T): number {
  if (a.pct == null && b.pct == null) return 0;
  if (a.pct == null) return -1;
  if (b.pct == null) return 1;
  return a.pct - b.pct;
}

function HeldChips({ items, empty, onSearch }: { items: RankingHeldChip[]; empty: ReactNode; onSearch: (code: string) => void }) {
  if (items.length === 0) {
    return <Typography.Text type="secondary" style={{ fontSize: 12 }}>{empty}</Typography.Text>;
  }
  return (
    <>
      {items.map((item) => {
        const rank = item.rank ?? null;
        const title =
          item.nodeRank != null && rank != null
            ? `节点 ${item.nodeRank} → 今日 ${rank}；点击搜索`
            : rank != null
              ? `今日 ${rank}；点击搜索`
              : `当前已跌出排名池；点击搜索`;
        return (
          <Tooltip key={item.code} title={item.searchable === false ? `${title}；不参与权益排名` : title}>
            <Tag
              color={item.tone ?? 'blue'}
              style={{ cursor: item.searchable === false ? 'default' : 'pointer' }}
              onClick={() => {
                if (item.searchable !== false) onSearch(item.code);
              }}
            >
              {item.code} {shortName(item.name)} {rank ?? '—'}
              {item.weight != null ? ` · ${Math.round(item.weight * 100)}%` : ''}
            </Tag>
          </Tooltip>
        );
      })}
    </>
  );
}

function PreviewMoveTags({ items, color }: { items: RankingMove[]; color: string }) {
  if (items.length === 0) {
    return <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: '22px' }}>—</Typography.Text>;
  }
  return (
    <>
      {items.map((item) => (
        <Tooltip key={item.code} title={item.name ?? item.code}>
          <Tag color={color} style={{ marginInlineEnd: 0 }}>
            {item.code}
            {item.extra ? ` ${item.extra}` : ''}
          </Tag>
        </Tooltip>
      ))}
    </>
  );
}

/**
 * 固定两行（预计买入 / 预计卖出），避免两策略卡片因预览行数不同导致下方表格错位。
 * 预览只放代码和排名，名称放在 tooltip；明细在下方表格。
 */
function PreviewStrip({ preview, rowsEmpty }: { preview: RankingPreview; rowsEmpty: boolean }) {
  if (rowsEmpty) {
    return (
      <div style={{ minHeight: 48, fontSize: 12, lineHeight: '22px' }}>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>暂无排名数据，无法预览</Typography.Text>
      </div>
    );
  }
  return (
    <div style={{ display: 'grid', gap: 2, minHeight: 48, alignContent: 'start', fontSize: 12 }}>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', lineHeight: '22px' }}>
        <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: '22px', whiteSpace: 'nowrap' }}>
          预计买入
        </Typography.Text>
        <span style={{ display: 'inline-flex', gap: 4, flexWrap: 'wrap' }}>
          <PreviewMoveTags items={preview.buy} color="red" />
        </span>
      </div>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', lineHeight: '22px' }}>
        <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: '22px', whiteSpace: 'nowrap' }}>
          预计卖出
        </Typography.Text>
        <span style={{ display: 'inline-flex', gap: 4, flexWrap: 'wrap' }}>
          <PreviewMoveTags items={preview.sell} color="green" />
        </span>
        {(preview.note || (preview.buy.length === 0 && preview.sell.length === 0)) && (
          <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: '22px' }}>
            · {preview.note ?? '下一节点预计不变'}
          </Typography.Text>
        )}
      </div>
    </div>
  );
}

/**
 * 进攻/防御排名共用外壳。
 * 两种策略只提供行适配、状态渲染和特有列，外层标题/元信息/搜索/当前持仓/下一节点预览/分页保持一致。
 */
export default function StrategyRankingCard<T extends RankingRowBase>({
  title,
  tags,
  meta,
  rows,
  totalLabel,
  scoreLabel,
  rankTone,
  segmentLabel,
  renderStatus,
  extraColumns = [],
  held,
  heldLabel = '当前持仓',
  heldEmpty,
  preview,
  prevRankAvailable = false,
  loading = false,
  error,
  errorTitle,
  footer,
  progress,
  expandedRowRender,
  rowClassName,
  emptyText,
}: Props<T>) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const filtered = useMemo(() => {
    const text = keyword.trim().toLowerCase();
    if (!text) return rows;
    return rows.filter((row) =>
      `${row.code} ${row.name ?? ''} ${row.theme ?? ''}`.toLowerCase().includes(text),
    );
  }, [rows, keyword]);

  const columns: ColumnsType<T> = [
    {
      title: '排名',
      width: 54,
      render: (_, row) => (row.rank == null ? <Tag>—</Tag> : <Tag color={rankTone(row)}>{row.rank}</Tag>),
    },
    { title: '代码', dataIndex: 'code', width: 70 },
    {
      title: '名称',
      dataIndex: 'name',
      width: 126,
      ellipsis: true,
      render: (name: string | null | undefined, row: T) => (
        <span title={name ?? row.code}>{name ?? row.code}</span>
      ),
    },
    {
      title: scoreLabel,
      dataIndex: 'score',
      width: 66,
      align: 'right',
      render: (value: number | null) => fmtNum(value, 3),
    },
    {
      title: '当日涨跌',
      dataIndex: 'pct',
      width: 88,
      align: 'right',
      sorter: comparePct,
      sortDirections: ['descend', 'ascend'],
      render: (value: number | null) => <span style={{ color: returnColor(value) }}>{fmtSignedPct(value)}</span>,
    },
    ...(segmentLabel
      ? [
          {
            title: (
              <Tooltip title={`${segmentLabel}：从区间起点到区间终点的涨跌；不是当日收益。`}>
                <span>{segmentLabel}</span>
              </Tooltip>
            ),
            dataIndex: 'segmentPct',
            width: 92,
            align: 'right',
            sorter: (a: T, b: T) => (a.segmentPct ?? -Infinity) - (b.segmentPct ?? -Infinity),
            sortDirections: ['descend', 'ascend'],
            render: (value: number | null | undefined) => (
              <span style={{ color: returnColor(value) }}>
                {value == null ? '—' : fmtSignedPct(value)}
              </span>
            ),
          } as ColumnsType<T>[number],
        ]
      : []),
    ...(renderStatus
      ? [
          {
            title: (
              <Tooltip title="持仓 = 当前正式持仓；入选 = 按今日排名若调仓的目标名单（仅调仓日或规则切换时执行）。">
                <span>状态</span>
              </Tooltip>
            ),
            width: 112,
            render: (_: unknown, row: T) => renderStatus(row),
          } as ColumnsType<T>[number],
        ]
      : []),
    {
      title: (
        <Tooltip title="前一交易日排名 → 本次快照排名（按交易日，不是买入节点）；昨日未入池显示「昨未入池」，昨日快照缺失显示 —。">
          <span>排名变化</span>
        </Tooltip>
      ),
      width: 88,
      render: (_, row) => {
        const prevRank = row.prevRank ?? null;
        const currentRank = row.currentRank ?? null;
        if (prevRank == null) {
          if (prevRankAvailable && currentRank != null) {
            return (
              <Tooltip title="昨日未进入评分池/候选池（规模、成交额或流动性门槛变化），今日新进；没有昨日排名可对比。">
                <Tag color="cyan">昨未入池</Tag>
              </Tooltip>
            );
          }
          return <Typography.Text type="secondary">—</Typography.Text>;
        }
        return (
          <Space size={4}>
            <Tag color="default">{prevRank}</Tag>
            <Typography.Text type="secondary">→</Typography.Text>
            {currentRank == null ? (
              <Tooltip title={`昨日第 ${prevRank} 名，本次快照已跌出评分池`}>
                <Tag>掉出</Tag>
              </Tooltip>
            ) : (
              <Tag color={rankTone(row)}>{currentRank}</Tag>
            )}
          </Space>
        );
      },
    },
    ...extraColumns,
  ];

  /** 手机端保留“排名 / 标的 / 分数 / 当日涨跌”，把状态、排名变化和附加列收进标的下方或折叠区。 */
  const mobileColumns: ColumnsType<T> = [
    {
      title: '排名',
      width: 40,
      render: (_, row) => (row.rank == null ? <Tag>—</Tag> : <Tag color={rankTone(row)}>{row.rank}</Tag>),
    },
    {
      title: '标的',
      width: 100,
      render: (_, row) => (
        <div style={{ lineHeight: 1.35, minWidth: 0 }}>
          <Space size={4} wrap>
            <Typography.Text strong>{row.code}</Typography.Text>
            <Typography.Text ellipsis style={{ maxWidth: 92 }}>
              {shortName(row.name, 12)}
            </Typography.Text>
            {renderStatus?.(row)}
          </Space>
          {segmentLabel && row.segmentPct != null ? (
            <div style={{ fontSize: 11, color: 'var(--pentad-muted)' }}>
              {segmentLabel} {fmtSignedPct(row.segmentPct)}
            </div>
          ) : row.theme ? (
            <div style={{ fontSize: 11, color: 'var(--pentad-muted)' }}>{row.theme}</div>
          ) : null}
        </div>
      ),
    },
    {
      title: scoreLabel,
      dataIndex: 'score',
      width: 50,
      align: 'right',
      render: (value: number | null) => fmtNum(value, 3),
    },
    {
      title: '当日',
      dataIndex: 'pct',
      width: 64,
      align: 'right',
      sorter: comparePct,
      sortDirections: ['descend', 'ascend'],
      render: (value: number | null) => (
        <span style={{ color: returnColor(value) }}>{fmtSignedPct(value)}</span>
      ),
    },
  ];

  if (error) {
    return <Alert type="error" showIcon message={errorTitle} description={String(error)} />;
  }

  const handleSearch = (value: string) => {
    setKeyword(value);
    setPage(1);
  };

  // 让表格宽度等于列宽之和，两策略的前缀列宽才会一致；多出的列只影响横向滚动范围。
  const tableWidth =
    columns.reduce((sum, column) => sum + (typeof column.width === 'number' ? column.width : 0), 0) + 32;

  return (
    <Card
      size="small"
      style={{ minWidth: 0, maxWidth: '100%' }}
      title={
        <Space size={8} wrap={false}>
          {title}
          {tags}
        </Space>
      }
      extra={
        <Tooltip title={meta}>
          <Typography.Text
            type="secondary"
            style={{
              display: 'block',
              maxWidth: 420,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              fontSize: 12,
            }}
          >
            {meta}
          </Typography.Text>
        </Tooltip>
      }
    >
      {progress && <div style={{ marginBottom: 8 }}>{progress}</div>}
      <Space size={6} wrap style={{ marginBottom: 8 }}>
        <Input.Search
          allowClear
          size="small"
          value={keyword}
          placeholder="搜索代码/名称/主题"
          style={{ width: isMobile ? '100%' : 240 }}
          onSearch={handleSearch}
          onChange={(event) => handleSearch(event.target.value)}
        />
        {keyword && (
          <Button size="small" onClick={() => handleSearch('')}>
            清除筛选
          </Button>
        )}
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {keyword ? `已按“${keyword}”筛选` : '支持全量搜索'} · {totalLabel} {rows.length} 只 · 当前筛选 {filtered.length} 只
        </Typography.Text>
      </Space>

      {held !== undefined && (
        <div
          style={{
            display: 'flex',
            alignItems: 'flex-start',
            alignContent: 'flex-start',
            gap: 6,
            flexWrap: 'wrap',
            minHeight: 58,
            marginBottom: 8,
          }}
        >
          <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: '22px' }}>
            {heldLabel}
            {held.length > 0 ? `（${held.length} 只）` : ''}
          </Typography.Text>
          <HeldChips items={held} empty={heldEmpty} onSearch={handleSearch} />
        </div>
      )}

      {preview && (
        <div style={{ marginBottom: 8 }}>
          <Tooltip title="只按最新排名预览，不改变策略状态；节点执行前不会调仓。">
            <Typography.Text type="secondary" style={{ display: 'block', fontSize: 12, lineHeight: '20px' }}>
              下一节点预览
            </Typography.Text>
          </Tooltip>
          <PreviewStrip preview={preview} rowsEmpty={rows.length === 0} />
        </div>
      )}

      <Table<T>
        size="small"
        rowKey={(row) => row.code}
        loading={loading}
        columns={isMobile ? mobileColumns : columns}
        dataSource={filtered}
        tableLayout={isMobile ? 'fixed' : undefined}
        pagination={{
          current: page,
          pageSize: isMobile ? 10 : pageSize,
          simple: isMobile,
          showSizeChanger: !isMobile,
          pageSizeOptions: ['20', '50', '100'],
          showTotal: (total) => `共 ${total} 只`,
          onChange: (nextPage, nextSize) => {
            setPage(nextPage);
            setPageSize(nextSize);
          },
        }}
        scroll={isMobile ? undefined : { x: tableWidth }}
        onChange={(_pagination, _filters, _sorter, info) => {
          if (info.action === 'sort') setPage(1);
        }}
        locale={{ emptyText: keyword ? '没有匹配的 ETF' : (emptyText ?? '暂无排名数据') }}
        rowClassName={rowClassName}
        onRow={() => ({ style: { cursor: expandedRowRender ? 'pointer' : undefined } })}
        expandable={
          expandedRowRender
            ? {
                expandedRowRender,
                rowExpandable: () => true,
                expandRowByClick: true,
                columnWidth: 32,
              }
            : undefined
        }
      />
      {footer && (
        <div style={{ display: 'flex', alignItems: 'flex-start', minHeight: 32, marginTop: 8 }}>
          <Typography.Text type="secondary" style={{ fontSize: 11, lineHeight: '16px' }}>
            {footer}
          </Typography.Text>
        </div>
      )}
    </Card>
  );
}
