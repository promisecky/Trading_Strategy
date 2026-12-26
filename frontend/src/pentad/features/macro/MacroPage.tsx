import { Alert, Card, Col, DatePicker, Empty, Row, Space, Statistic, Table, Tag, Tooltip, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useSearchParams } from 'react-router-dom';
import type { MacroDailyRow } from '@pentad/api/types';
import { fmtNum, fmtPct, fmtSignedPct, returnColor } from '@pentad/shared/format';
import { MACRO_REGIMES } from '@pentad/features/macro/regime';
import MacroHistoryChart from '@pentad/features/macro/MacroHistoryChart';
import { useMacroDaily, useMacroHistory } from '@pentad/features/macro/useMacroDaily';

const { RangePicker } = DatePicker;

function gap(close: number | null, ma: number | null): number | null {
  if (close == null || ma == null || ma === 0) return null;
  return close / ma - 1;
}

const columns: ColumnsType<MacroDailyRow> = [
  { title: '日期', dataIndex: 'signal_date', width: 110 },
  {
    title: '状态',
    dataIndex: 'regime',
    width: 124,
    render: (value: MacroDailyRow['regime']) => {
      const meta = value ? MACRO_REGIMES[value] : null;
      return meta ? (
        <Tooltip title={meta.description}>
          <Tag color={meta.color}>{meta.label}</Tag>
        </Tooltip>
      ) : (
        '—'
      );
    },
  },
  {
    title: (
      <Tooltip title="当日发生份额拆分（method='split' 且 ratio>1）的 ETF 数；不含申赎 flow 与份额合并。">
        <span>当日拆分ETF</span>
      </Tooltip>
    ),
    dataIndex: 'split_etf_count',
    width: 108,
    align: 'right',
    render: (value: number | null | undefined) =>
      value == null ? '—' : `${value} 只`,
  },
  {
    title: (
      <Tooltip title="截至当日、过去20个交易日内发生份额拆分的不同ETF数；客观事实，不含策略惩罚。">
        <span>20日拆分ETF</span>
      </Tooltip>
    ),
    dataIndex: 'split_etf_count_20d',
    width: 112,
    align: 'right',
    render: (value: number | null | undefined) =>
      value == null ? '—' : `${value} 只`,
  },
  {
    title: '沪深300',
    dataIndex: 'hs300_close',
    width: 100,
    align: 'right',
    render: (value: number | null) => fmtNum(value, 2),
  },
  {
    title: 'MA250',
    dataIndex: 'hs300_ma250',
    width: 100,
    align: 'right',
    render: (value: number | null) => fmtNum(value, 2),
  },
  {
    title: '偏离',
    key: 'gap',
    width: 86,
    align: 'right',
    render: (_, row) => {
      const value = gap(row.hs300_close, row.hs300_ma250);
      return <span style={{ color: returnColor(value) }}>{fmtSignedPct(value)}</span>;
    },
  },
  {
    title: 'breadth60',
    dataIndex: 'breadth60',
    width: 100,
    align: 'right',
    render: (value: number | null, row) => (
      <span>
        {fmtPct(value)}
        <Typography.Text type="secondary" style={{ marginLeft: 4, fontSize: 11 }}>
          / {fmtPct(row.breadth_threshold, 0)}
        </Typography.Text>
      </span>
    ),
  },
  {
    title: '风险',
    dataIndex: 'risk_condition',
    width: 80,
    render: (value: number | null) =>
      value === 1 ? <Tag color="red">成立</Tag> : <Tag color="green">解除</Tag>,
  },
  {
    title: '涨 / 跌 / 平',
    key: 'counts',
    width: 100,
    align: 'right',
    render: (_, row) => `${row.ret1_up ?? '—'} / ${row.ret1_down ?? '—'} / ${row.ret1_flat ?? '—'}`,
  },
  {
    title: '上涨占比',
    dataIndex: 'ret1_up_ratio',
    width: 90,
    align: 'right',
    render: (value: number | null) => fmtPct(value, 1),
  },
  {
    title: '10日均上涨',
    dataIndex: 'up_ratio_ma10',
    width: 104,
    align: 'right',
    render: (value: number | null) => fmtPct(value, 1),
  },
  {
    title: '下跌占比',
    dataIndex: 'ret1_down_ratio',
    width: 90,
    align: 'right',
    render: (value: number | null) => fmtPct(value, 1),
  },
  {
    title: '中位涨跌',
    dataIndex: 'median_ret1',
    width: 94,
    align: 'right',
    render: (value: number | null) => (
      <span style={{ color: returnColor(value) }}>{fmtSignedPct(value)}</span>
    ),
  },
  {
    title: 'HS300 Vol20',
    dataIndex: 'hs300_vol20',
    width: 112,
    align: 'right',
    render: (value: number | null) => fmtPct(value, 2),
  },
  {
    title: '主题份额增长20日',
    dataIndex: 'theme_share_growth20',
    width: 132,
    align: 'right',
    render: (value: number | null) => fmtSignedPct(value, 2),
  },
  {
    title: '生成时间',
    dataIndex: 'generated_at',
    width: 158,
    render: (value: string | null) => value ?? '—',
  },
];

/** 数据字典 · 宏观数据：分页回溯 fact_macro_daily，含覆盖/新鲜度。 */
export default function MacroData() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get('page') || '1') || 1);
  const pageSize = Math.min(200, Math.max(10, Number(params.get('page_size') || '50') || 50));
  const start = params.get('start');
  const end = params.get('end');

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(patch)) {
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setParams(next);
  };

  const data = useMacroDaily({ page, pageSize, start, end });
  const history = useMacroHistory({ start, end });
  const coverage = data.data?.coverage;
  const historyRows = history.data?.rows ?? [];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title="宏观数据 · 每日事实"
      >
        {coverage?.stale && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`宏观事实落后：最新行情日 ${coverage.latest_daily_date}，事实只到 ${coverage.last_date}`}
          />
        )}
        <Row gutter={[16, 16]}>
          <Col xs={12} md={6}>
            <Statistic title="覆盖交易日" value={coverage?.rows ?? 0} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="数据区间" value={`${coverage?.first_date ?? '—'} ~ ${coverage?.last_date ?? '—'}`} valueStyle={{ fontSize: 16 }} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="最新行情日" value={coverage?.latest_daily_date ?? '—'} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="最新生成" value={coverage?.latest_generated_at ?? '—'} valueStyle={{ fontSize: 14 }} />
          </Col>
        </Row>
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 10, fontSize: 12 }}>
          只读 fact_macro_daily：breadth60 仅统计当日有真实 K 线的权益 ETF；风险条件 = breadth60 &lt; 阈值且沪深300 在 MA250 下方。
          HS300 Vol20 与主题份额增长20日由宏观事实回填写入；策略层再按参数计算暴露路径与过热乘数。
          10日均上涨 = 上涨占比的10日均值（至少5期，且与引擎回测口径一致）。
          份额拆分事实来自 fact_macro_split_daily：只统计 method='split' 且 ratio&gt;1 的拆分（不含申赎 flow 与份额合并）；20日拆分ETF = 截至当日滚动20个交易日发生拆分的不同ETF家数（客观事实，不含策略惩罚），展开行可看当日拆分事件。
          全天候执行口径：危险象限且 10 日均上涨 ETF 占比 &gt; 35% 才新开防御，已在防御中需 ≤ 30% 或风险条件解除才退出。
        </Typography.Text>
      </Card>

      <Card title="宏观事实 · 日线走势">
        <Space wrap style={{ marginBottom: 12 }}>
          <RangePicker
            allowClear
            value={start || end ? [start ? dayjs(start) : null, end ? dayjs(end) : null] : null}
            onChange={(values) =>
              update({
                start: values?.[0]?.format('YYYY-MM-DD') ?? null,
                end: values?.[1]?.format('YYYY-MM-DD') ?? null,
                page: '1',
              })
            }
          />
          <Typography.Text type="secondary">共 {historyRows.length || data.data?.total || 0} 个交易日</Typography.Text>
          <Typography.Text type="secondary">日线；滚轮或底部滑块缩放，悬停查看当日全部宏观事实</Typography.Text>
        </Space>
        {history.error && (
          <Alert type="error" showIcon message={`宏观走势加载失败：${String(history.error)}`} style={{ marginBottom: 12 }} />
        )}
        {historyRows.length ? (
          <MacroHistoryChart rows={historyRows} />
        ) : (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={history.isLoading ? '加载中…' : '该区间没有宏观事实'}
          />
        )}
      </Card>

      <Card title="宏观事实明细">
        {data.error && (
          <Alert type="error" showIcon message={`宏观数据加载失败：${String(data.error)}`} style={{ marginBottom: 12 }} />
        )}
        <Table<MacroDailyRow>
          rowKey="signal_date"
          size="small"
          loading={data.isFetching}
          columns={columns}
          dataSource={data.data?.rows ?? []}
          scroll={{ x: 1800 }}
          expandable={{
            rowExpandable: (record) => Boolean(record.split_events?.length),
            expandedRowRender: (record) => (
              <Space direction="vertical" size={4}>
                <Typography.Text style={{ fontSize: 12 }}>
                  当日份额拆分：{record.split_event_count ?? 0} 只 · 滚动20日拆分 ETF：
                  {record.split_etf_count_20d ?? 0} 只（事件 {record.split_event_count_20d ?? 0} 次
                  {record.split_ratio_max_20d != null
                    ? `，最大比例 ${fmtNum(record.split_ratio_max_20d, 2)}×`
                    : ''}
                  ）
                </Typography.Text>
                <Space size={[6, 6]} wrap>
                  {(record.split_events ?? []).map((event) => (
                    <Tag key={event.code}>
                      {event.code} {event.name ?? ''} · {fmtNum(event.ratio, 2)}×
                    </Tag>
                  ))}
                </Space>
              </Space>
            ),
          }}
          pagination={{
            current: page,
            pageSize,
            total: data.data?.total ?? 0,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100', '200'],
            showTotal: (total) => `共 ${total} 个交易日`,
            onChange: (nextPage, nextSize) =>
              update({ page: String(nextPage), page_size: String(nextSize) }),
          }}
          locale={{ emptyText: data.isLoading ? '加载中…' : '该区间没有宏观事实' }}
        />
      </Card>
    </Space>
  );
}
