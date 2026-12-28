import { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Card, Col, Descriptions, Empty, Grid, Row, Segmented, Space, Spin, Statistic, Table, Tag, Tooltip, Typography, theme } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { Link, useLocation, useParams } from 'react-router-dom';
import { PENTAD_BASE, dataLibraryPath } from '@pentad/app/routes';
import MacdStatePanel from './kline/MacdStatePanel';
import { buildCandleOption } from './kline/candleOption';
import { buildSharesOption } from './kline/sharesOption';
import { buildShareDeltaOption } from './kline/shareDeltaOption';
import { QUANTITY_COLOR, returnColor } from '@pentad/shared/format';
import { useEtfs, useKline, useMacdStates, useShares } from '@pentad/features/etfs/useEtfs';
import type { EChartsType } from 'echarts';
import type { DailyBar, KlineBar, KlinePeriod, SharesPoint } from '@pentad/api/types';

const PERIOD_OPTIONS: Array<{ label: string; value: KlinePeriod }> = [
  { label: '日K', value: 'day' },
  { label: '周K', value: 'week' },
  { label: '月K', value: 'month' },
];

const PERIOD_LABEL: Record<KlinePeriod, string> = { day: '日', week: '周', month: '月' };

const RANGE_OPTIONS = [
  { label: '1年', value: 0 },
  { label: '3年', value: 1 },
  { label: '6年', value: 2 },
  { label: '全部', value: 3 },
];

// 同一个"年限"在日/周/月K下对应的根数不同。
const RANGE_LIMITS: Record<KlinePeriod, number[]> = {
  day: [250, 750, 1500, 6000],
  week: [52, 156, 312, 1200],
  month: [12, 36, 72, 300],
};

const pct = (v: number) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%`;

function closes(bars: DailyBar[]): number[] {
  return bars.map((b) => b.close).filter((v): v is number => v != null);
}

function periodReturn(values: number[], back: number): number | null {
  if (values.length < 2) return null;
  const last = values[values.length - 1];
  const first = values[Math.max(0, values.length - 1 - back)];
  return first ? last / first - 1 : null;
}

function shareChange(points: SharesPoint[]): number | null {
  if (points.length < 2) return null;
  return points[points.length - 1].shares_yi - points[0].shares_yi;
}

function fmt(value: number | null | undefined, digits = 3): string {
  return value == null || !Number.isFinite(value) ? '—' : value.toFixed(digits);
}

const AMOUNT_BASIS_LABEL: Record<string, string> = {
  raw: '未复权',
  qfq_fallback: '前复权回退',
  mixed: '混合',
};

export default function EtfDetail() {
  const { code = '' } = useParams();
  const location = useLocation();
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const { token } = theme.useToken();
  const [period, setPeriod] = useState<KlinePeriod>('day');
  const [rangeIndex, setRangeIndex] = useState(1);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const { data: etfs } = useEtfs();
  const limit = RANGE_LIMITS[period][rangeIndex];
  const kline = useKline(code, period, limit);
  const daily = useKline(code, 'day', RANGE_LIMITS.day[rangeIndex]);
  const macdStates = useMacdStates(code);
  const shares = useShares(code, 2000);

  const meta = useMemo(() => (etfs ?? []).find((x) => x.code === code), [etfs, code]);
  const backState = location.state as { from?: string } | null;
  const backTo = backState?.from ?? dataLibraryPath('etfs');
  // state.from 现在是带 /pentad 前缀的完整路径；判断归属时先剥离前缀
  const localBack =
    backTo.startsWith(`${PENTAD_BASE}/`) || backTo === PENTAD_BASE
      ? backTo.slice(PENTAD_BASE.length) || '/'
      : backTo;
  const backLabel =
    localBack.includes('#rankings') || localBack.startsWith('/dictionary/data/rankings')
      ? '← 返回排名'
      : localBack.includes('#today') || localBack.startsWith('/dictionary/today')
        ? '← 返回今日'
        : localBack.includes('#etfs') ||
            localBack.startsWith('/dictionary/data/etfs') ||
            localBack === '/etfs'
          ? '← 返回清单'
          : '← 返回数据字典';
  const bars = useMemo(() => kline.data?.bars ?? [], [kline.data]);
  const dailyBars = useMemo(() => daily.data?.bars ?? [], [daily.data]);
  // K 线点击按像素换算交易日：蜡烛实体、空白区、成交量/ MACD 区都能选中，
  // 不再要求点中 1px 宽的蜡烛（large 关闭后逐根元素仍保留，但空白区没有元素事件）。
  const barsRef = useRef<KlineBar[]>([]);
  const chartRef = useRef<EChartsType | null>(null);
  useEffect(() => {
    barsRef.current = bars;
  }, [bars]);
  const sharePoints = useMemo(() => shares.data?.rows ?? [], [shares.data]);

  const candleOption = useMemo(() => buildCandleOption(bars), [bars]);
  const sharesOption = useMemo(() => buildSharesOption(sharePoints), [sharePoints]);
  const shareDeltaOption = useMemo(() => buildShareDeltaOption(sharePoints), [sharePoints]);

  const dailyCloses = useMemo(() => closes(dailyBars), [dailyBars]);
  const latestClose = dailyCloses.length ? dailyCloses[dailyCloses.length - 1] : null;
  const ret60 = periodReturn(dailyCloses, 60);
  const chartCloses = useMemo(() => closes(bars), [bars]);
  const retWindow = periodReturn(chartCloses, chartCloses.length - 1);
  const latestShares = sharePoints.length ? sharePoints[sharePoints.length - 1].shares_yi : null;
  const sharesDiff = shareChange(sharePoints);
  const selectedDaily = useMemo(
    () => dailyBars.find((bar) => bar.date === selectedDate) ?? null,
    [dailyBars, selectedDate],
  );
  const selectedBar = useMemo(() => {
    if (!bars.length) return null;
    return bars.find((bar) => bar.date === selectedDate) ?? bars[bars.length - 1];
  }, [bars, selectedDate]);
  const rawView: DailyBar | KlineBar | null = selectedDaily ?? selectedBar;
  const selectedSeries: Array<DailyBar | KlineBar> = selectedDaily ? dailyBars : bars;
  const selectedIndex = rawView ? selectedSeries.findIndex((bar) => bar.date === rawView.date) : -1;
  const selectedPrev = selectedIndex > 0 ? selectedSeries[selectedIndex - 1] : null;
  const selectedChange =
    rawView?.close != null && selectedPrev?.close ? rawView.close / selectedPrev.close - 1 : null;
  const rawRows = useMemo(() => [...dailyBars].reverse(), [dailyBars]);
  const rawColumns: ColumnsType<DailyBar> = [
    { title: '日期', dataIndex: 'date', width: 100, fixed: 'left' },
    { title: '开盘', dataIndex: 'open', width: 82, align: 'right', render: (v: number | null) => fmt(v) },
    { title: '收盘', dataIndex: 'close', width: 82, align: 'right', render: (v: number | null) => fmt(v) },
    { title: '最高', dataIndex: 'high', width: 82, align: 'right', render: (v: number | null) => fmt(v) },
    { title: '最低', dataIndex: 'low', width: 82, align: 'right', render: (v: number | null) => fmt(v) },
    {
      title: '未复权收盘',
      dataIndex: 'raw_close',
      width: 104,
      align: 'right',
      render: (v: number | null) => fmt(v),
    },
    {
      title: '成交量',
      dataIndex: 'volume',
      width: 100,
      align: 'right',
      render: (v: number | null) => (v == null ? '—' : v.toLocaleString()),
    },
    {
      title: <Tooltip title="成交量(手) × 价格 × 100；价格优先未复权收盘，缺失时回退前复权">成交额(亿)</Tooltip>,
      dataIndex: 'amount_yi',
      width: 100,
      align: 'right',
      render: (v: number | null) => (v == null ? '—' : v.toFixed(2)),
    },
    {
      title: '口径',
      dataIndex: 'amount_basis',
      width: 92,
      render: (v: string | null | undefined) => AMOUNT_BASIS_LABEL[v ?? ''] ?? '—',
    },
    {
      title: <Tooltip title="按份额发布日对齐；该日披露的是上一交易日的份额">份额(亿份)</Tooltip>,
      dataIndex: 'shares_yi',
      width: 132,
      align: 'right',
      render: (v: number | null, row) => (
        <Space size={4}>
          <span>{v == null ? '—' : v.toFixed(2)}</span>
          {row.share_event === 'split' && (
            <Tooltip
              title={`份额折算 ×${Number(row.share_ratio ?? 0).toFixed(2)}：份额数量变化，不是申购/赎回；策略资金因子已按折算归一`}
            >
              <Tag color="orange" style={{ marginInlineEnd: 0 }}>
                折算
              </Tag>
            </Tooltip>
          )}
        </Space>
      ),
    },
    {
      title: <Tooltip title="T-1 份额（严格早于当日，策略同口径） × 当日未复权价；折算日不会把 AUM 放大整数倍">AUM(亿)</Tooltip>,
      dataIndex: 'aum_yi',
      width: 92,
      align: 'right',
      render: (v: number | null) => (v == null ? '—' : v.toFixed(2)),
    },
  ];

  const mobileRawColumns: ColumnsType<DailyBar> = [
    { title: '日期', dataIndex: 'date', width: 92 },
    { title: '收盘', dataIndex: 'close', width: 76, align: 'right', render: (v: number | null) => fmt(v) },
    { title: '最高', dataIndex: 'high', width: 76, align: 'right', render: (v: number | null) => fmt(v) },
    { title: '最低', dataIndex: 'low', width: 76, align: 'right', render: (v: number | null) => fmt(v) },
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card size="small">
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Space align="baseline" wrap>
            <Typography.Title level={4} style={{ margin: 0 }}>
              {meta?.name ?? code}
            </Typography.Title>
            <Tag>{code}</Tag>
            {meta?.fund_type && <Tag color="blue">{meta.fund_type}</Tag>}
            <Link to={backTo}>{backLabel}</Link>
          </Space>
          <Descriptions size="small" column={{ xs: 1, sm: 2, md: 4 }}>
            <Descriptions.Item label="K线区间">
              {meta?.daily_first ? `${meta.daily_first} ~ ${meta.daily_last}` : '—'}
            </Descriptions.Item>
            <Descriptions.Item label="K线行数">{meta?.daily_rows.toLocaleString() ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="份额行数">{meta?.shares_rows.toLocaleString() ?? '—'}</Descriptions.Item>
            <Descriptions.Item label="份额截至">{meta?.shares_last ?? '—'}</Descriptions.Item>
          </Descriptions>
        </Space>
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={12} md={5}>
          <Card size="small">
            <Statistic title="最新收盘" value={latestClose ?? undefined} precision={3} />
          </Card>
        </Col>
        <Col xs={12} md={5}>
          <Card size="small">
            <Statistic
              title="近60日涨跌"
              value={ret60 == null ? '—' : pct(ret60)}
              valueStyle={{ color: (ret60 ?? 0) >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)' }}
            />
          </Card>
        </Col>
        <Col xs={12} md={5}>
          <Card size="small">
            <Statistic
              title="图表区间涨跌"
              value={retWindow == null ? '—' : pct(retWindow)}
              valueStyle={{ color: (retWindow ?? 0) >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)' }}
            />
          </Card>
        </Col>
        <Col xs={12} md={5}>
          <Card size="small">
            <Statistic title="最新份额(亿份)" value={latestShares ?? undefined} precision={2} />
          </Card>
        </Col>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title={<Tooltip title="份额数量变化，不是收益率">区间份额变化(亿份)</Tooltip>}
              value={sharesDiff == null ? '—' : `${sharesDiff >= 0 ? '+' : ''}${sharesDiff.toFixed(2)}`}
              valueStyle={{ color: QUANTITY_COLOR }}
            />
          </Card>
        </Col>
      </Row>

      <MacdStatePanel states={macdStates.data?.states} loading={macdStates.isLoading} />

      <Card
        size="small"
        title={`${PERIOD_LABEL[period]}K线 · 成交量 · 成交额 · MACD · 份额变化`}
        extra={
          <Space wrap size={8}>
            <Segmented
              options={PERIOD_OPTIONS}
              value={period}
              onChange={(v) => setPeriod(v as KlinePeriod)}
            />
            <Segmented
              options={RANGE_OPTIONS}
              value={rangeIndex}
              onChange={(v) => setRangeIndex(v as number)}
            />
          </Space>
        }
      >
        <Spin spinning={kline.isLoading}>
          {kline.error ? (
            <Alert type="warning" showIcon message="该标的暂无K线数据" description={String(kline.error.message)} />
          ) : candleOption ? (
            <ThemedECharts
              option={candleOption}
              style={{ height: 560 }}
              notMerge
              onChartReady={(chart) => {
                if (chartRef.current === chart) return;
                chartRef.current = chart;
                chart.getZr().on('click', (event) => {
                  const point: [number, number] = [event.offsetX, event.offsetY];
                  const gridIndex = [0, 1, 2, 3].find((index) => chart.containPixel({ gridIndex: index }, point));
                  if (gridIndex == null) return;
                  const pixel = chart.convertFromPixel({ gridIndex }, point);
                  if (!Array.isArray(pixel)) return;
                  const index = Math.round(Number(pixel[0]));
                  const series = barsRef.current;
                  if (!Number.isFinite(index) || series.length === 0) return;
                  const bar = series[Math.max(0, Math.min(index, series.length - 1))];
                  if (bar) setSelectedDate(bar.date);
                });
              }}
            />
          ) : (
            <Empty description="K线数据不足" />
          )}
        </Spin>
      </Card>

      <Card
        size="small"
        title="选中K线原始数据"
        extra={<Typography.Text type="secondary">{selectedDaily ? '日线' : `${PERIOD_LABEL[period]}K线`} · 点击图表或下方表格切换</Typography.Text>}
      >
        {rawView ? (
          <Space direction="vertical" size={4} style={{ width: '100%' }}>
          <Descriptions size="small" column={{ xs: 1, sm: 2, md: 4 }}>
            <Descriptions.Item label="日期">{rawView.date}</Descriptions.Item>
            <Descriptions.Item label={selectedDaily ? '涨跌幅' : `${PERIOD_LABEL[period]}涨跌幅`}>
              <span style={{ color: returnColor(selectedChange) }}>{selectedChange == null ? '—' : pct(selectedChange)}</span>
            </Descriptions.Item>
            <Descriptions.Item label="开盘 / 收盘">{`${fmt(rawView.open)} / ${fmt(rawView.close)}`}</Descriptions.Item>
            <Descriptions.Item label="最高 / 最低">{`${fmt(rawView.high)} / ${fmt(rawView.low)}`}</Descriptions.Item>
            <Descriptions.Item label="未复权收盘">{fmt(rawView.raw_close)}</Descriptions.Item>
            <Descriptions.Item label="成交量">{rawView.volume == null ? '—' : `${rawView.volume.toLocaleString()} 手`}</Descriptions.Item>
            <Descriptions.Item label="成交额">
              {rawView.amount_yi == null ? '—' : `${rawView.amount_yi.toFixed(2)} 亿`}
              {rawView.amount_basis ? `（${AMOUNT_BASIS_LABEL[rawView.amount_basis] ?? rawView.amount_basis}）` : ''}
            </Descriptions.Item>
            <Descriptions.Item label="份额">
              {rawView.shares_yi == null ? '—' : `${rawView.shares_yi.toFixed(2)} 亿份`}
              {rawView.share_event === 'split' && (
                <Tooltip
                  title={`份额折算 ×${Number(rawView.share_ratio ?? 0).toFixed(2)}：份额数量变化，不是申购/赎回`}
                >
                  <Tag color="orange" style={{ marginLeft: 6 }}>
                    折算×{Number(rawView.share_ratio ?? 0).toFixed(2)}
                  </Tag>
                </Tooltip>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="AUM（T-1份额）">
              {rawView.aum_yi == null ? '—' : `${rawView.aum_yi.toFixed(2)} 亿`}
              {rawView.shares_t1_yi != null && (
                <Typography.Text type="secondary" style={{ marginLeft: 4, fontSize: 11 }}>
                  （{rawView.shares_t1_yi.toFixed(2)} 亿份）
                </Typography.Text>
              )}
            </Descriptions.Item>
          </Descriptions>
          {rawView.share_event === 'split' && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              该日份额发生折算（×{Number(rawView.share_ratio ?? 0).toFixed(2)}），是份额口径变化，不是申购；AUM 使用
              T-1 份额 × 当日价格，与策略口径一致。
            </Typography.Text>
          )}
          </Space>
        ) : (
          <Empty description="点击 K 线查看原始数据" />
        )}
      </Card>

      <Card size="small" title={`原始数据（${RANGE_OPTIONS[rangeIndex].label}，${dailyBars.length} 个交易日）`}>
        <Table<DailyBar>
          rowKey="date"
          size="small"
          columns={isMobile ? mobileRawColumns : rawColumns}
          dataSource={rawRows}
          pagination={{ pageSize: 20, showSizeChanger: false }}
          scroll={isMobile ? undefined : { x: 1120 }}
          onRow={(row) => ({
            onClick: () => setSelectedDate(row.date),
            style: row.date === rawView?.date ? { background: token.colorPrimaryBg } : undefined,
          })}
        />
      </Card>

      <Card size="small" title="份额走势（亿份）">
        <Spin spinning={shares.isLoading}>
          {shares.error ? (
            <Alert type="warning" showIcon message="该标的暂无份额数据" description={String(shares.error.message)} />
          ) : sharesOption ? (
            <ThemedECharts option={sharesOption} style={{ height: 260 }} notMerge />
          ) : (
            <Empty description="份额数据不足" />
          )}
        </Spin>
      </Card>

      <Card
        size="small"
        title="每日份额变化（T−T-1，亿份）"
        extra={
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            正=一级市场净申购 · 负=净赎回 · 折算日已还原口径
          </Typography.Text>
        }
      >
        <Spin spinning={shares.isLoading}>
          {shares.error ? (
            <Alert type="warning" showIcon message="该标的暂无份额数据" description={String(shares.error.message)} />
          ) : shareDeltaOption ? (
            <ThemedECharts option={shareDeltaOption} style={{ height: 240 }} notMerge />
          ) : (
            <Empty description="份额数据不足" />
          )}
        </Spin>
      </Card>
    </Space>
  );
}
