import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Row,
  Segmented,
  Space,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import type {
  AllWeatherDayRow,
  AllWeatherPnl,
  AllWeatherPosition,
  AllWeatherTrade,
} from '@pentad/api/types';
import {
  QUANTITY_COLOR,
  fmtNum,
  fmtPct,
  fmtSignedPct,
  fmtSignedPp,
  returnColor,
} from '@pentad/shared/format';
import { useAllWeatherDay, useAllWeatherDays } from '@pentad/features/allweather/useAllWeather';

const STATE_LABEL: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };
const REGIME_LABEL: Record<string, string> = { bull: '牛市', bear: '熊市' };
const STATUS_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: '已计算', value: 'ok' },
  { label: '降级', value: 'degraded' },
  { label: '阻断', value: 'blocked' },
  { label: '未计算', value: 'missing' },
];

function stateTag(state: string | null | undefined) {
  if (!state) return <Tag>—</Tag>;
  const color = state === 'attack' ? 'red' : state === 'defense' ? 'orange' : 'default';
  return <Tag color={color}>{STATE_LABEL[state] ?? state}</Tag>;
}

function regimeTag(regime: string | null | undefined) {
  if (!regime) return <Tag>—</Tag>;
  return <Tag color={regime === 'bull' ? 'red' : 'green'}>{REGIME_LABEL[regime] ?? regime}</Tag>;
}

function statusTag(status: string, note?: string | null) {
  const meta =
    status === 'ok'
      ? { color: 'green', text: '已计算' }
      : status === 'degraded'
        ? { color: 'orange', text: '降级' }
        : status === 'blocked'
          ? { color: 'red', text: '阻断' }
          : { color: 'default', text: '未计算' };
  const tag = <Tag color={meta.color}>{meta.text}</Tag>;
  return note ? <Tooltip title={note}>{tag}</Tooltip> : tag;
}

function actionTag(action: string) {
  return action === 'buy' ? <Tag color="red">买入</Tag> : <Tag color="green">卖出</Tag>;
}

function sleeveTag(sleeve: string | null | undefined) {
  return sleeve ? stateTag(sleeve) : <Tag>—</Tag>;
}

interface ViewProps {
  params: URLSearchParams;
  update: (patch: Record<string, string | null>) => void;
}

/** 数据字典 · 全天候日度：每日一个槽位，点击查看组合计算详情。 */
export default function AllWeatherData() {
  const [params, setParams] = useSearchParams();
  const date = params.get('date');
  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(patch)) {
      if (value == null || value === '') next.delete(key);
      else next.set(key, value);
    }
    setParams(next);
  };
  return date ? (
    <AllWeatherDetail date={date} onBack={() => update({ date: null })} />
  ) : (
    <AllWeatherDates params={params} update={update} />
  );
}

function AllWeatherDates({ params, update }: ViewProps) {
  const page = Math.max(1, Number(params.get('wpage') || '1') || 1);
  const pageSize = Math.min(200, Math.max(10, Number(params.get('wpage_size') || '50') || 50));
  const statusParam = params.get('wstatus');
  const status =
    statusParam && ['ok', 'degraded', 'blocked', 'missing'].includes(statusParam)
      ? statusParam
      : null;
  const query = useAllWeatherDays({ page, pageSize, status });
  const summary = query.data?.summary;

  const columns: ColumnsType<AllWeatherDayRow> = useMemo(
    () => [
      {
        title: '日期',
        dataIndex: 'date',
        width: 112,
        render: (value: string) => <Typography.Link>{value}</Typography.Link>,
      },
      {
        title: '状态',
        dataIndex: 'status',
        width: 88,
        render: (value: string, row) => statusTag(value, row.data_note),
      },
      {
        title: '组合',
        dataIndex: 'state',
        width: 82,
        render: (value: string | null) => stateTag(value),
      },
      {
        title: '宏观',
        dataIndex: 'regime',
        width: 78,
        render: (value: string | null) => regimeTag(value),
      },
      {
        title: '暴露目标',
        dataIndex: 'overlay_exposure',
        width: 76,
        align: 'right',
        render: (value: number | null) => (value == null ? '—' : fmtPct(value, 0)),
      },
      {
        title: '结构乘数',
        dataIndex: 'theme_risk_multiplier',
        width: 82,
        align: 'right',
        render: (value: number | null) => (value == null ? '—' : fmtPct(value, 0)),
      },
      {
        title: '调仓',
        width: 150,
        render: (_, row) => {
          if (!row.computed) return <Typography.Text type="secondary">—</Typography.Text>;
          const tag = row.is_rebalance ? <Tag color="processing">调仓</Tag> : <Tag>持有</Tag>;
          return (
            <Tooltip title={row.reason ?? undefined}>
              <Space size={4} wrap>
                {tag}
                <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                  {row.reason ?? ''}
                </Typography.Text>
              </Space>
            </Tooltip>
          );
        },
      },
      {
        title: '净值',
        dataIndex: 'nav',
        width: 96,
        align: 'right',
        render: (value: number | null) => (value == null ? '—' : fmtNum(value, 4)),
      },
      {
        title: '当日收益',
        dataIndex: 'day_return',
        width: 96,
        align: 'right',
        render: (value: number | null) => (
          <span style={{ color: returnColor(value) }}>{value == null ? '—' : fmtSignedPct(value)}</span>
        ),
      },
      {
        title: '本段收益',
        dataIndex: 'segment_return',
        width: 96,
        align: 'right',
        render: (value: number | null) => (
          <span style={{ color: returnColor(value) }}>{value == null ? '—' : fmtSignedPct(value)}</span>
        ),
      },
      {
        title: (
          <Tooltip title="调仓日旧持仓段的最终累计收益；非调仓日为空。">
            <span>上段收益</span>
          </Tooltip>
        ),
        dataIndex: 'closed_segment_return',
        width: 96,
        align: 'right',
        render: (value: number | null) => (
          <span style={{ color: returnColor(value) }}>{value == null ? '—' : fmtSignedPct(value)}</span>
        ),
      },
      {
        title: '持仓',
        dataIndex: 'positions_count',
        width: 70,
        align: 'right',
      },
      {
        title: '交易',
        dataIndex: 'trade_count',
        width: 70,
        align: 'right',
      },
    ],
    [],
  );

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title="全天候日度 · 日期槽位"
        extra={<Typography.Text type="secondary">每个交易日一个槽位；点日期查看计算详情</Typography.Text>}
      >
        {summary && summary.missing > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${summary.missing} 个交易日未计算（覆盖 ${summary.computed}/${summary.days}）`}
            description="需补算历史全天候日度；未计算日没有状态/持仓/交易记录。"
          />
        )}
        {summary && summary.blocked > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${summary.blocked} 个交易日未形成调仓`}
            description="阻断日保持上一持仓且不重置调仓计时；初始日进攻候选为空也会记一条。打开日期查看 data_note。"
          />
        )}
        {summary && summary.degraded > 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${summary.degraded} 个降级日`}
            description="通常是防御候选为空（100% 国债）或持仓缺当日行情；已按事实记录，不是缺失。"
          />
        )}
        <Row gutter={[16, 16]}>
          <Col xs={12} md={5}>
            <Statistic title="已计算交易日" value={summary?.computed ?? 0} suffix={summary ? ` / ${summary.days}` : ''} />
          </Col>
          <Col xs={12} md={5}>
            <Statistic title="未计算" value={summary?.missing ?? 0} />
          </Col>
          <Col xs={12} md={5}>
            <Statistic title="调仓日" value={summary?.rebalances ?? 0} />
          </Col>
          <Col xs={12} md={5}>
            <Statistic title="降级 / 阻断" value={`${summary?.degraded ?? 0} / ${summary?.blocked ?? 0}`} />
          </Col>
          <Col xs={12} md={4}>
            <Statistic title="最新净值" value={summary?.last_nav == null ? '—' : fmtNum(summary.last_nav, 4)} />
          </Col>
        </Row>
        <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0, fontSize: 12 }}>
          区间 {query.data?.start ?? '—'} ~ {query.data?.end ?? '—'} · 最新状态 {summary?.last_state ? STATE_LABEL[summary.last_state] ?? summary.last_state : '—'} ·
          最新日期 {summary?.latest_date ?? '—'} · 状态/净值来自 allweather_state_daily；持仓、PnL、交易分别在对应日度表。
        </Typography.Paragraph>
      </Card>

      <Card
        title="交易日期"
        extra={<Typography.Text type="secondary">共 {query.data?.total ?? 0} 个槽位</Typography.Text>}
      >
        <Space wrap style={{ marginBottom: 12 }}>
          <Segmented
            value={status ?? 'all'}
            options={STATUS_OPTIONS}
            onChange={(value) => update({ wstatus: value === 'all' ? null : String(value), wpage: '1' })}
          />
        </Space>
        {query.error && (
          <Alert type="error" showIcon message={`全天候日度加载失败：${String(query.error)}`} style={{ marginBottom: 12 }} />
        )}
        <Table<AllWeatherDayRow>
          rowKey="date"
          size="small"
          loading={query.isFetching}
          columns={columns}
          dataSource={query.data?.rows ?? []}
          scroll={{ x: 1236 }}
          onRow={(row) => ({
            onClick: () => update({ date: row.date }),
            style: { cursor: 'pointer' },
          })}
          pagination={{
            current: page,
            pageSize,
            total: query.data?.total ?? 0,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100', '200'],
            showTotal: (total) => `共 ${total} 个交易日`,
            onChange: (nextPage, nextSize) =>
              update({ wpage: String(nextPage), wpage_size: String(nextSize) }),
          }}
          locale={{ emptyText: '没有匹配的日期槽位' }}
        />
      </Card>
    </Space>
  );
}

function AllWeatherDetail({ date, onBack }: { date: string; onBack: () => void }) {
  const query = useAllWeatherDay(date);
  const state = query.data?.state;

  if (query.error) {
    return (
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Button onClick={onBack}>← 返回日期列表</Button>
        <Alert type="error" showIcon message={`${date} 加载失败：${String(query.error)}`} />
      </Space>
    );
  }
  if (!query.data) {
    return (
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Button onClick={onBack}>← 返回日期列表</Button>
        <Card loading />
      </Space>
    );
  }
  if (!query.data.computed || !state) {
    return (
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Button onClick={onBack}>← 返回日期列表</Button>
        <Card title={`${date} · 全天候日度`}>
          <Empty description="该交易日尚未计算；运行 allweather_backfill.py 后再查看" />
        </Card>
      </Space>
    );
  }

  const positionColumns: ColumnsType<AllWeatherPosition> = [
    { title: '代码', dataIndex: 'code', width: 86 },
    { title: '名称', dataIndex: 'name', width: 150, ellipsis: true },
    { title: '腿', dataIndex: 'sleeve', width: 76, render: (value: string) => sleeveTag(value) },
    {
      title: '权重',
      dataIndex: 'weight',
      width: 90,
      align: 'right',
      render: (value: number) => fmtPct(value, 2),
    },
    {
      title: '收盘',
      dataIndex: 'close',
      width: 90,
      align: 'right',
      render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
    },
    { title: '价格日', dataIndex: 'price_date', width: 112 },
    {
      title: '状态',
      dataIndex: 'stale',
      width: 74,
      render: (value: number) => (value ? <Tag color="orange">陈旧</Tag> : <Tag color="green">当日</Tag>),
    },
    { title: '建仓日', dataIndex: 'entry_date', width: 112 },
  ];

  const pnlColumns: ColumnsType<AllWeatherPnl> = [
    { title: '代码', dataIndex: 'code', width: 86 },
    { title: '名称', dataIndex: 'name', width: 150, ellipsis: true },
    { title: '腿', dataIndex: 'sleeve', width: 76, render: (value: string) => sleeveTag(value) },
    {
      title: '期初权重',
      dataIndex: 'weight_start',
      width: 90,
      align: 'right',
      render: (value: number) => fmtPct(value, 2),
    },
    {
      title: '期初收盘',
      dataIndex: 'close_start',
      width: 96,
      align: 'right',
      render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
    },
    {
      title: '期末收盘',
      dataIndex: 'close_end',
      width: 96,
      align: 'right',
      render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
    },
    {
      title: '当日涨跌',
      dataIndex: 'day_return',
      width: 96,
      align: 'right',
      render: (value: number | null) => (
        <span style={{ color: returnColor(value) }}>{value == null ? '—' : fmtSignedPct(value)}</span>
      ),
    },
    {
      title: '贡献',
      dataIndex: 'contribution',
      width: 96,
      align: 'right',
      render: (value: number) => (
        <span style={{ color: returnColor(value) }}>{fmtSignedPct(value, 4)}</span>
      ),
    },
    {
      title: '状态',
      dataIndex: 'stale',
      width: 74,
      render: (value: number) => (value ? <Tag color="orange">陈旧</Tag> : <Tag color="green">当日</Tag>),
    },
  ];

  const tradeColumns: ColumnsType<AllWeatherTrade> = [
    { title: '#', dataIndex: 'seq', width: 48, align: 'right' },
    { title: '代码', dataIndex: 'code', width: 86 },
    { title: '名称', dataIndex: 'name', width: 150, ellipsis: true },
    { title: '动作', dataIndex: 'action', width: 76, render: (value: string) => actionTag(value) },
    {
      title: '前权重',
      dataIndex: 'prev_weight',
      width: 88,
      align: 'right',
      render: (value: number) => fmtPct(value, 2),
    },
    {
      title: '目标权重',
      dataIndex: 'target_weight',
      width: 88,
      align: 'right',
      render: (value: number) => fmtPct(value, 2),
    },
    {
      title: (
        <Tooltip title="组合权重变动，单位百分点；不是收益率。">
          <span>变动(pp)</span>
        </Tooltip>
      ),
      dataIndex: 'delta_weight',
      width: 92,
      align: 'right',
      render: (value: number) => (
        <span style={{ color: QUANTITY_COLOR }}>{fmtSignedPp(value, 2)}</span>
      ),
    },
    {
      title: '价格',
      dataIndex: 'price',
      width: 90,
      align: 'right',
      render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
    },
    { title: '价格日', dataIndex: 'price_date', width: 112 },
    { title: '原因', dataIndex: 'reason', width: 150, ellipsis: true },
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space wrap>
        <Button onClick={onBack}>← 返回日期列表</Button>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {date} · 全天候日度详情
        </Typography.Title>
        {statusTag(state.data_status ?? 'ok', state.data_note)}
      </Space>

      <Card size="small" title="组合状态">
        <Descriptions size="small" column={{ xs: 1, md: 2, xl: 3 }} bordered>
          <Descriptions.Item label="状态切换">
            {stateTag(state.state_before)} → {stateTag(state.state)}
          </Descriptions.Item>
          <Descriptions.Item label="宏观状态">{regimeTag(state.regime)}</Descriptions.Item>
          <Descriptions.Item label="是否调仓">
            {state.is_rebalance ? <Tag color="processing">调仓</Tag> : <Tag>持有</Tag>}
          </Descriptions.Item>
          <Descriptions.Item label="原因">{state.reason}</Descriptions.Item>
          <Descriptions.Item label="上次调仓">{state.last_rebalance_date ?? '—'}</Descriptions.Item>
          <Descriptions.Item label="距上次调仓">
            {state.days_since_rebalance == null ? '—' : `${state.days_since_rebalance} 个交易日`}
          </Descriptions.Item>
          <Descriptions.Item label="净值">
            {fmtNum(state.nav, 4)}
            <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
              当日 {fmtSignedPct(state.day_return)}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="本段收益">
            <span style={{ color: returnColor(state.segment_return) }}>{fmtSignedPct(state.segment_return)}</span>
            <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
              {state.segment_start_date ?? '—'} → {date}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="上段收益">
            <span style={{ color: returnColor(state.closed_segment_return) }}>
              {state.closed_segment_return == null ? '—' : fmtSignedPct(state.closed_segment_return)}
            </span>
          </Descriptions.Item>
          <Descriptions.Item label="现金权重">{state.cash_weight == null ? '—' : fmtPct(state.cash_weight, 2)}</Descriptions.Item>
          <Descriptions.Item label="暴露路径信号">
            {state.overlay_exposure == null ? '—' : fmtPct(state.overlay_exposure, 2)}
            {state.overlay_exposure_start != null && (
              <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
                盘前 {fmtPct(state.overlay_exposure_start, 2)}
              </Typography.Text>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="结构风控乘数">
            {state.theme_risk_multiplier == null ? '—' : fmtPct(state.theme_risk_multiplier, 2)}
          </Descriptions.Item>
          <Descriptions.Item label="换手率">{state.turnover == null ? '—' : fmtPct(state.turnover, 2)}</Descriptions.Item>
          <Descriptions.Item label="贡献合计">{fmtSignedPct(state.contribution_sum, 4)}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card size="small" title="宏观与计算输入">
        <Descriptions size="small" column={{ xs: 1, md: 2, xl: 3 }} bordered>
          <Descriptions.Item label="宏观日期">{state.macro_date ?? '—'}</Descriptions.Item>
          <Descriptions.Item label="breadth60">
            {state.breadth60 == null ? '—' : fmtPct(state.breadth60)}
            <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
              / 阈值 {state.breadth_threshold == null ? '—' : fmtPct(state.breadth_threshold)}
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="风险条件">
            {state.risk_condition == null ? '—' : state.risk_condition ? <Tag color="red">成立</Tag> : <Tag color="green">未成立</Tag>}
          </Descriptions.Item>
          <Descriptions.Item label="10日均上涨ETF">
            {state.up_ratio_ma10 == null ? '—' : fmtPct(state.up_ratio_ma10)}
            <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
              / 恐慌阈值 35%
            </Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="沪深300">{state.hs300_close == null ? '—' : fmtNum(state.hs300_close, 2)}</Descriptions.Item>
          <Descriptions.Item label="MA250">{state.hs300_ma250 == null ? '—' : fmtNum(state.hs300_ma250, 2)}</Descriptions.Item>
          <Descriptions.Item label="低于 MA250">{state.hs300_below_ma250 ? '是' : '否'}</Descriptions.Item>
          <Descriptions.Item label="沪深300 20日波动">
            {state.overlay_vol20 == null ? '—' : fmtPct(state.overlay_vol20, 2)}
          </Descriptions.Item>
          <Descriptions.Item label="规则版本">{state.rule_version ?? '—'}</Descriptions.Item>
          <Descriptions.Item label="qfq revision">
            <Typography.Text style={{ fontFamily: 'monospace' }}>{state.qfq_revision ?? '—'}</Typography.Text>
          </Descriptions.Item>
          <Descriptions.Item label="计算时间">{state.created_at ?? '—'}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card size="small" title={`收盘持仓 · ${query.data.positions.length} 只`}>
        <Table<AllWeatherPosition>
          rowKey="code"
          size="small"
          columns={positionColumns}
          dataSource={query.data.positions}
          pagination={false}
          scroll={{ x: 820 }}
          locale={{ emptyText: '当日空仓' }}
        />
      </Card>

      <Card size="small" title={`当日 PnL（按上一交易日持仓归因） · ${query.data.pnl.length} 只`}>
        <Table<AllWeatherPnl>
          rowKey="code"
          size="small"
          columns={pnlColumns}
          dataSource={query.data.pnl}
          pagination={false}
          scroll={{ x: 900 }}
          locale={{ emptyText: '当日无持仓收益' }}
        />
      </Card>

      <Card size="small" title={`收盘交易 · ${query.data.trades.length} 笔`}>
        <Table<AllWeatherTrade>
          rowKey={(row) => `${row.date}-${row.seq}`}
          size="small"
          columns={tradeColumns}
          dataSource={query.data.trades}
          pagination={false}
          scroll={{ x: 1050 }}
          locale={{ emptyText: '当日无交易' }}
        />
      </Card>
    </Space>
  );
}
