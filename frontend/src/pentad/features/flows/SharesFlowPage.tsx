import { ReloadOutlined } from '@ant-design/icons';
import {
  Button,
  Card,
  Col,
  DatePicker,
  Empty,
  Row,
  Segmented,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import type { EChartsType } from 'echarts';
import type { FlowMover } from '@pentad/api/types';
import { postJson } from '@pentad/api/client';
import ThemedECharts from '@pentad/shared/charts/ThemedECharts';
import { buildIndexChipOption, buildIndexCostOption, buildWaterfallOption } from './costOption';
import { buildFlowOption, pivotDaily } from './flowOption';
import {
  useFlowBuckets,
  useFlowCostIndex,
  useFlowDay,
  useFlowOverview,
  useFlowsDaily,
  useFlowsMeta,
  useFlowsRange,
} from './useFlows';

const PRESETS = [
  { label: '近3月', value: '3m' },
  { label: '近6月', value: '6m' },
  { label: '近1年', value: '1y' },
  { label: '2024起', value: '2024' },
  { label: '全部', value: 'all' },
];

const moverColumns: ColumnsType<FlowMover> = [
  { title: '代码', dataIndex: 'code', width: 76, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
  {
    title: '名称',
    dataIndex: 'name',
    ellipsis: true,
    render: (v: string | null) => v ?? '—',
  },
  {
    title: 'Δ份额(亿份)',
    dataIndex: 'delta_shares_yi',
    width: 100,
    align: 'right',
    render: (v: number) => <span style={{ color: 'var(--pentad-blue)' }}>{v >= 0 ? '+' : ''}{v.toFixed(2)}</span>,
  },
  {
    title: '金额(亿)',
    dataIndex: 'amt_yi',
    width: 84,
    align: 'right',
    render: (v: number) => <span style={{ color: 'var(--pentad-blue)' }}>{v >= 0 ? '+' : ''}{v.toFixed(1)}</span>,
  },
];

export default function SharesFlowPage() {
  const meta = useFlowsMeta();
  const [preset, setPreset] = useState('6m');
  const [customStart, setCustomStart] = useState<string | null>(null);
  const [hoverDay, setHoverDay] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [costLabel, setCostLabel] = useState<string | null>(null);

  const latest = meta.data?.latest_date ?? null;
  const start = useMemo(() => {
    if (customStart) return customStart;
    if (!latest) return '2024-01-01';
    if (preset === 'all') return meta.data?.first_date ?? '2015-01-01';
    if (preset === '2024') return '2024-01-01';
    const days = preset === '3m' ? 90 : preset === '6m' ? 180 : 365;
    return dayjs(latest).subtract(days, 'day').format('YYYY-MM-DD');
  }, [preset, customStart, latest, meta.data]);

  const daily = useFlowsDaily(start, latest ?? '');
  const range = useFlowsRange(start, latest ?? '');
  const points = useMemo(() => pivotDaily(daily.data?.rows ?? []), [daily.data]);
  const option = useMemo(() => buildFlowOption(points), [points]);
  const detailDay = hoverDay ?? latest;
  const dayDetail = useFlowDay(detailDay);
  const buckets = useFlowBuckets(start, latest ?? '');
  const overview = useFlowOverview(start, latest ?? '');
  // 默认选区间净申赎金额最大的指数堆（国家队主战场），用户可切换
  const activeLabel = costLabel ?? buckets.data?.rows?.[0]?.label ?? null;
  const cost = useFlowCostIndex(activeLabel ?? '', start, latest ?? '');
  const costOption = useMemo(() => buildIndexCostOption(cost.data?.series ?? []), [cost.data]);
  const chipOption = useMemo(
    () => buildIndexChipOption(cost.data?.chips ?? [], cost.data?.latest_level ?? null),
    [cost.data],
  );
  const waterfallOption = useMemo(() => buildWaterfallOption(overview.data?.cum_series ?? []), [overview.data]);
  const costPnl =
    cost.data?.latest_level && cost.data?.latest_cost
      ? cost.data.latest_level / cost.data.latest_cost - 1
      : null;
  const bucketOptions = (buckets.data?.rows ?? []).map((b) => ({ value: b.label, label: `${b.label}（${b.funds}只）` }));

  const totals = useMemo(() => {
    const total = points.reduce((acc, p) => acc + p.total, 0);
    const last = points.length ? points[points.length - 1] : null;
    return { total, last };
  }, [points]);

  const onRefresh = async () => {
    setRefreshing(true);
    try {
      await postJson('/api/ops/flows/refresh', { full: false });
      message.success('份额流量刷新任务已提交，完成后页面自动更新');
      window.setTimeout(() => {
        void meta.refetch();
        void daily.refetch();
        void range.refetch();
        setRefreshing(false);
      }, 8000);
    } catch (error) {
      setRefreshing(false);
      message.error(String((error as Error).message ?? error));
    }
  };

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Row align="middle" gutter={16}>
        <Col flex="auto">
          <Typography.Title level={4} style={{ margin: 0 }}>
            宽基 ETF 份额流量
          </Typography.Title>
          <Typography.Text type="secondary">
            仅宽基指数 ETF；一级市场净申赎 = Δ份额 × 未复权价；剔除新发募集与份额折算口径跳变；份额 T+1 披露
            {meta.data?.latest_date ? ` · 数据截至 ${meta.data.latest_date} · ${(meta.data.rows ?? 0).toLocaleString()} 行` : ''}
          </Typography.Text>
        </Col>
        <Col>
          <Button icon={<ReloadOutlined />} loading={refreshing} onClick={onRefresh}>
            刷新流量
          </Button>
        </Col>
      </Row>

      <Row gutter={12} align="middle">
        <Col>
          <Segmented
            options={PRESETS}
            value={customStart ? '' : preset}
            onChange={(v) => {
              setCustomStart(null);
              setPreset(String(v));
            }}
          />
        </Col>
        <Col>
          <DatePicker
            allowClear={false}
            value={customStart ? dayjs(customStart) : dayjs(start)}
            maxDate={latest ? dayjs(latest) : undefined}
            minDate={dayjs('2015-01-01')}
            onChange={(d) => d && setCustomStart(d.format('YYYY-MM-DD'))}
          />
        </Col>
        <Col flex="auto">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            区间 {start} → {latest ?? '—'} · {points.length} 个交易日
          </Typography.Text>
        </Col>
      </Row>

      <Row gutter={12}>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title="区间宽基净申赎(亿)"
              value={totals.total}
              precision={0}
              valueStyle={{ color: 'var(--pentad-blue)' }}
            />
          </Card>
        </Col>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title={`最新日净申赎(亿) ${totals.last?.date.slice(5) ?? ''}`}
              value={totals.last?.total ?? undefined}
              precision={0}
              valueStyle={{ color: 'var(--pentad-blue)' }}
            />
          </Card>
        </Col>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title="最新20日累计(亿)"
              value={totals.last?.cum20 ?? undefined}
              precision={0}
              valueStyle={{ color: 'var(--pentad-blue)' }}
            />
          </Card>
        </Col>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title="区间交易日"
              value={range.data?.trading_days ?? points.length}
              precision={0}
            />
          </Card>
        </Col>
        <Col xs={12} md={4}>
          <Card size="small">
            <Statistic
              title="区间累计Δ份额(亿份)"
              value={range.data?.total_delta_shares_yi ?? undefined}
              precision={0}
              valueStyle={{ color: 'var(--pentad-blue)' }}
            />
          </Card>
        </Col>
      </Row>

      <Card size="small" title="每日净申赎（亿元）· 悬停查看当日标的">
        <Spin spinning={daily.isLoading}>
          {option ? (
            <ThemedECharts
              option={option}
              style={{ height: 380 }}
              notMerge
              onChartReady={(chart: EChartsType) => {
                chart.on('updateAxisPointer', (...args: unknown[]) => {
                  const axesInfo = (args[0] as { axesInfo?: Array<{ value?: unknown }> } | undefined)?.axesInfo;
                  const value = axesInfo?.[0]?.value;
                  if (typeof value === 'number' && points[value]) {
                    setHoverDay(points[value].date);
                  }
                });
              }}
            />
          ) : (
            <Empty description="暂无份额流量数据，点击右上角刷新流量" />
          )}
        </Spin>
      </Card>

      <Card
        size="small"
        title="全宽基资金水位"
        extra={
          overview.data?.composite_pnl_pct != null && (
            <Typography.Text style={{ color: overview.data.composite_pnl_pct >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)' }}>
              综合浮盈 {overview.data.composite_pnl_pct >= 0 ? '+' : ''}{overview.data.composite_pnl_pct}%
              （累计弹药 {overview.data.total_cum_yi.toLocaleString()} 亿）
            </Typography.Text>
          )
        }
      >
        <Spin spinning={overview.isLoading}>
          {waterfallOption ? (
            <Row gutter={16}>
              <Col xs={24} md={14}>
                <ThemedECharts option={waterfallOption} style={{ height: 240 }} notMerge />
              </Col>
              <Col xs={24} md={10}>
                <Table
                  rowKey="label"
                  size="small"
                  pagination={false}
                  scroll={{ y: 200 }}
                  dataSource={overview.data?.buckets ?? []}
                  columns={[
                    { title: '指数', dataIndex: 'label' },
                    { title: '净投入(亿)', dataIndex: 'net_amt_yi', align: 'right', render: (v: number) => `${v >= 0 ? '+' : ''}${v.toFixed(0)}` },
                    { title: '估算成本', dataIndex: 'latest_cost', align: 'right', render: (v: number | null) => (v == null ? '—' : v.toFixed(1)) },
                    {
                      title: '浮盈',
                      dataIndex: 'pnl_pct',
                      align: 'right',
                      render: (v: number | null) =>
                        v == null ? '—' : <span style={{ color: v >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)' }}>{v >= 0 ? '+' : ''}{v}%</span>,
                    },
                  ]}
                />
              </Col>
            </Row>
          ) : (
            <Empty description="暂无流量数据" />
          )}
        </Spin>
      </Card>

      <Card
        size="small"
        title={`指数堆成本与筹码动线${activeLabel ? ` · ${activeLabel}` : ''}`}
        extra={
          <Space size={12}>
            {costPnl != null && (
              <Typography.Text style={{ color: costPnl >= 0 ? 'var(--pentad-up)' : 'var(--pentad-down)' }}>
                估算浮盈 {costPnl >= 0 ? '+' : ''}{(costPnl * 100).toFixed(1)}%
                {costPnl < 0 ? '（被套→护盘）' : costPnl > 0.2 ? '（浮盈→派发风险）' : ''}
              </Typography.Text>
            )}
            <Select
              size="small"
              style={{ width: 200 }}
              value={activeLabel ?? undefined}
              options={bucketOptions}
              onChange={setCostLabel}
              showSearch
            />
          </Space>
        }
      >
        <Spin spinning={cost.isLoading}>
          {costOption && chipOption ? (
            <Row gutter={16}>
              <Col xs={24} md={15}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  指数点位 vs 合并估算成本（{cost.data?.funds ?? 0} 只同指数基金合并；价在成本下=被套惜售，远高于成本=派发诱因）
                </Typography.Text>
                <ThemedECharts option={costOption} style={{ height: 300 }} notMerge />
              </Col>
              <Col xs={24} md={9}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  建仓筹码成本分布（红=当前点位所在档；峰=支撑/压力密集区）
                </Typography.Text>
                <ThemedECharts option={chipOption} style={{ height: 300 }} notMerge />
              </Col>
            </Row>
          ) : (
            <Empty description="该指数堆区间内无申赎流量" />
          )}
        </Spin>
      </Card>

      <Card
        size="small"
        title={`当日明细 ${detailDay ?? ''}`}
        extra={<Typography.Text type="secondary" style={{ fontSize: 12 }}>悬停主图切换日期</Typography.Text>}
      >
        <Spin spinning={dayDetail.isLoading}>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Typography.Text strong style={{ fontSize: 12 }}>净申购 TOP</Typography.Text>
              <Table<FlowMover>
                rowKey="code"
                size="small"
                pagination={false}
                columns={moverColumns}
                dataSource={dayDetail.data?.top_in ?? []}
              />
            </Col>
            <Col xs={24} md={12}>
              <Typography.Text strong style={{ fontSize: 12 }}>净赎回 TOP</Typography.Text>
              <Table<FlowMover>
                rowKey="code"
                size="small"
                pagination={false}
                columns={moverColumns}
                dataSource={dayDetail.data?.top_out ?? []}
              />
            </Col>
          </Row>
        </Spin>
      </Card>

      <Card size="small" title="区间统计">
        <Spin spinning={range.isLoading}>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Typography.Text strong style={{ fontSize: 12 }}>区间净申购 TOP20</Typography.Text>
              <Table<FlowMover>
                rowKey="code"
                size="small"
                pagination={false}
                scroll={{ y: 320 }}
                columns={moverColumns}
                dataSource={range.data?.top_in ?? []}
              />
            </Col>
            <Col xs={24} md={12}>
              <Typography.Text strong style={{ fontSize: 12 }}>区间净赎回 TOP20</Typography.Text>
              <Table<FlowMover>
                rowKey="code"
                size="small"
                pagination={false}
                scroll={{ y: 320 }}
                columns={moverColumns}
                dataSource={range.data?.top_out ?? []}
              />
            </Col>
          </Row>
          {range.data?.biggest_days?.length ? (
            <Space wrap size={8} style={{ marginTop: 12 }}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>宽基单日金额最大的交易日：</Typography.Text>
              {range.data.biggest_days.slice(0, 8).map((d) => (
                <Tag key={d.date} color={d.amt_yi >= 0 ? 'blue' : 'default'}>
                  {d.date} {d.amt_yi >= 0 ? '+' : ''}{d.amt_yi.toFixed(0)}亿
                </Tag>
              ))}
            </Space>
          ) : null}
        </Spin>
      </Card>
    </Space>
  );
}
