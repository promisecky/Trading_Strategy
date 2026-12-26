import { Alert, Descriptions, Empty, Modal, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMemo } from 'react';
import type {
  AllWeatherPnl,
  AllWeatherPosition,
  AllWeatherTrade,
  RecordsOverviewRow,
  RecordsStrategy,
} from '@pentad/api/types';
import { useAllWeatherDay } from '@pentad/features/allweather/useAllWeather';
import { compareByName, fmtNum, fmtPct, fmtSignedPct, fmtSignedPp, returnColor } from '@pentad/shared/format';
import { RECORDS_REGIMES, chartRegimeOf } from './recordsChartOption';

const STATE_LABEL: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };
const REGIME_LABEL: Record<string, string> = { bull: '牛市', bear: '熊市' };
const STRATEGY_LABEL: Record<RecordsStrategy, string> = {
  allweather: '全天候策略',
  pure_attack: '纯进攻策略',
  pure_defense: '纯防守策略',
  attack_cash: '牛攻熊空策略',
};

function stateTag(state: string | null | undefined) {
  if (!state) return <Tag>—</Tag>;
  const color = state === 'attack' ? 'red' : state === 'defense' ? 'orange' : 'default';
  return <Tag color={color}>{STATE_LABEL[state] ?? state}</Tag>;
}

interface AttributionRow {
  code: string;
  name: string | null;
  startWeight: number;
  endWeight: number;
  dayReturn: number | null;
  contribution: number;
  close: number | null;
  action: 'hold' | 'buy' | 'sell';
}

/** 把盘前归因和收盘持仓合成一张表：同一只 ETF 的权重变化、涨跌、贡献一眼可见。 */
function buildAttribution(
  pnl: AllWeatherPnl[],
  positions: AllWeatherPosition[],
): AttributionRow[] {
  const rows = new Map<string, AttributionRow>();
  for (const item of pnl) {
    rows.set(item.code, {
      code: item.code,
      name: item.name,
      startWeight: item.weight_start,
      endWeight: 0,
      dayReturn: item.day_return,
      contribution: item.contribution,
      close: item.close_end,
      action: 'hold',
    });
  }
  for (const item of positions) {
    const current = rows.get(item.code);
    if (current) {
      current.endWeight = item.weight;
      current.name = current.name ?? item.name;
      current.close = item.close ?? current.close;
    } else {
      rows.set(item.code, {
        code: item.code,
        name: item.name,
        startWeight: 0,
        endWeight: item.weight,
        dayReturn: null,
        contribution: 0,
        close: item.close,
        action: 'buy',
      });
    }
  }
  return [...rows.values()]
    .map((row) => {
      const action: AttributionRow['action'] =
        row.startWeight > 0 && row.endWeight > 0 ? 'hold' : row.endWeight > 0 ? 'buy' : 'sell';
      return { ...row, action };
    })
    .sort(compareByName);
}

const attributionColumns: ColumnsType<AttributionRow> = [
  { title: '代码', dataIndex: 'code', width: 76 },
  { title: '名称', dataIndex: 'name', width: 160, render: (value: string | null) => value ?? '—' },
  {
    title: '状态',
    dataIndex: 'action',
    width: 66,
    render: (value: AttributionRow['action']) =>
      value === 'buy' ? (
        <Tag color="red">新买</Tag>
      ) : value === 'sell' ? (
        <Tag color="green">卖出</Tag>
      ) : (
        <Tag>持有</Tag>
      ),
  },
  {
    title: '盘前权重',
    dataIndex: 'startWeight',
    width: 84,
    align: 'right',
    render: (value: number) => fmtPct(value, 2),
  },
  {
    title: '收盘权重',
    dataIndex: 'endWeight',
    width: 84,
    align: 'right',
    render: (value: number) => fmtPct(value, 2),
  },
  {
    title: '当日涨跌',
    dataIndex: 'dayReturn',
    width: 84,
    align: 'right',
    render: (value: number | null) => (
      <span style={{ color: returnColor(value) }}>{fmtSignedPct(value)}</span>
    ),
  },
  {
    title: '贡献',
    dataIndex: 'contribution',
    width: 80,
    align: 'right',
    render: (value: number) => (
      <span style={{ color: returnColor(value) }}>{fmtSignedPp(value)}</span>
    ),
  },
  {
    title: '收盘价',
    dataIndex: 'close',
    width: 80,
    align: 'right',
    render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
  },
];

const tradeColumns: ColumnsType<AllWeatherTrade> = [
  {
    title: '动作',
    dataIndex: 'action',
    width: 72,
    render: (value: string) => (value === 'buy' ? <Tag color="red">买入</Tag> : <Tag color="green">卖出</Tag>),
  },
  { title: '代码', dataIndex: 'code', width: 82 },
  { title: '名称', dataIndex: 'name', width: 160, render: (value: string | null) => value ?? '—' },
  {
    title: '调仓前 → 目标',
    width: 150,
    align: 'right',
    render: (_, row) => (
      <span>
        {fmtPct(row.prev_weight, 2)} → {fmtPct(row.target_weight, 2)}
      </span>
    ),
  },
  {
    title: '变动(pp)',
    dataIndex: 'delta_weight',
    width: 92,
    align: 'right',
    render: (value: number) => (
      <span style={{ color: 'var(--pentad-blue)' }}>{fmtSignedPp(value, 2)}</span>
    ),
  },
  {
    title: '价格',
    dataIndex: 'price',
    width: 84,
    align: 'right',
    render: (value: number | null) => (value == null ? '—' : fmtNum(value, 3)),
  },
];

export default function RecordDayModal({
  date,
  overviewRow,
  strategy = 'allweather',
  onClose,
}: {
  date: string | null;
  overviewRow?: RecordsOverviewRow;
  strategy?: RecordsStrategy;
  onClose: () => void;
}) {
  const detail = useAllWeatherDay(date, strategy === 'allweather' ? undefined : strategy);
  const state = detail.data?.state;
  const quadrant = overviewRow ? chartRegimeOf(overviewRow) : null;
  const quadrantMeta = quadrant ? RECORDS_REGIMES[quadrant] : null;
  const attribution = useMemo(
    () => buildAttribution(detail.data?.pnl ?? [], detail.data?.positions ?? []),
    [detail.data?.pnl, detail.data?.positions],
  );
  const trades = detail.data?.trades ?? [];
  const contributionTotal = attribution.reduce((sum, row) => sum + row.contribution, 0);

  return (
    <Modal
      title={date ? `${date} · ${STRATEGY_LABEL[strategy]} · ${state ? (STATE_LABEL[state.state] ?? state.state) : '日度记录'}` : '日度记录'}
      open={Boolean(date)}
      onCancel={onClose}
      footer={null}
      width={980}
      wrapClassName="record-day-modal"
      destroyOnHidden
    >
      {detail.error ? (
        <Alert type="error" showIcon message="日度记录加载失败" description={String(detail.error)} />
      ) : detail.isLoading ? (
        <Empty description="加载中…" />
      ) : !state ? (
        <Empty description="该日没有全天候记录" />
      ) : (
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <Space wrap size={8}>
            {stateTag(state.state)}
            <Tag color={state.regime === 'bear' ? 'green' : 'red'}>
              {REGIME_LABEL[state.regime ?? ''] ?? state.regime ?? '—'}
            </Tag>
            {quadrantMeta && <Tag color={quadrantMeta.color}>{quadrantMeta.label}</Tag>}
            {state.is_rebalance && <Tag color="gold">换仓日</Tag>}
            {state.data_status === 'degraded' && <Tag color="orange">降级</Tag>}
            {state.data_status === 'blocked' && <Tag color="red">阻断</Tag>}
            <Tag>{state.reason_text ?? state.reason}</Tag>
          </Space>

          <Descriptions size="small" bordered column={{ xs: 1, sm: 2, md: 4 }}>
            <Descriptions.Item label="净值">{fmtNum(state.nav, 4)}</Descriptions.Item>
            <Descriptions.Item label="当日收益">
              <span style={{ color: returnColor(state.day_return) }}>{fmtSignedPct(state.day_return)}</span>
            </Descriptions.Item>
            <Descriptions.Item label="本段收益">
              <span style={{ color: returnColor(state.segment_return) }}>{fmtSignedPct(state.segment_return)}</span>
            </Descriptions.Item>
            <Descriptions.Item label="上段收益">
              <span style={{ color: returnColor(state.closed_segment_return) }}>
                {state.closed_segment_return == null ? '—' : fmtSignedPct(state.closed_segment_return)}
              </span>
            </Descriptions.Item>
            <Descriptions.Item label="回撤">
              <span style={{ color: 'var(--pentad-down)' }}>
                {overviewRow?.drawdown == null ? '—' : fmtSignedPct(overviewRow.drawdown)}
              </span>
            </Descriptions.Item>
            <Descriptions.Item label="持仓">
              {state.positions_count ?? detail.data?.positions.length ?? 0} 只 · 现金 {fmtPct(state.cash_weight, 2)}
            </Descriptions.Item>
            <Descriptions.Item label="暴露路径信号">
              {fmtPct(state.overlay_exposure, 2)}
              {state.overlay_vol20 != null && (
                <Typography.Text type="secondary" style={{ marginLeft: 6, fontSize: 11 }}>
                  vol20 {fmtPct(state.overlay_vol20, 2)}
                </Typography.Text>
              )}
            </Descriptions.Item>
            <Descriptions.Item label="结构风控乘数">
              {state.theme_risk_multiplier == null ? '—' : fmtPct(state.theme_risk_multiplier, 2)}
            </Descriptions.Item>
            <Descriptions.Item label="广度">{fmtPct(state.breadth60, 2)} / {fmtPct(state.breadth_threshold, 0)}</Descriptions.Item>
            <Descriptions.Item label="10日均上涨ETF">{fmtPct(state.up_ratio_ma10, 1)}</Descriptions.Item>
            <Descriptions.Item label="沪深300">
              {fmtNum(state.hs300_close, 2)} / MA250 {fmtNum(state.hs300_ma250, 2)}
            </Descriptions.Item>
          </Descriptions>

          <Table<AttributionRow>
            size="small"
            rowKey="code"
            title={() => (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'baseline',
                  justifyContent: 'space-between',
                  gap: 12,
                  flexWrap: 'wrap',
                }}
              >
                <span>持仓与当日归因</span>
                <Typography.Text type="secondary" style={{ fontSize: 11, fontWeight: 400 }}>
                  盘前权重 → 收盘权重；贡献为对组合当日收益的贡献
                </Typography.Text>
              </div>
            )}
            columns={attributionColumns}
            dataSource={attribution}
            pagination={false}
            scroll={{ x: 714 }}
            locale={{ emptyText: '现金 100%' }}
            summary={() => (
              <Table.Summary.Row>
                <Table.Summary.Cell index={0} colSpan={5}>
                  <Typography.Text strong>合计</Typography.Text>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={5} align="right">
                  <span style={{ color: returnColor(state.day_return) }}>{fmtSignedPct(state.day_return)}</span>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={6} align="right">
                  <span style={{ color: returnColor(contributionTotal) }}>{fmtSignedPp(contributionTotal)}</span>
                </Table.Summary.Cell>
                <Table.Summary.Cell index={7} />
              </Table.Summary.Row>
            )}
          />

          <Space direction="vertical" size={6} style={{ width: '100%' }}>
            <Typography.Text strong style={{ fontSize: 13 }}>
              当日成交
            </Typography.Text>
            {trades.length > 0 ? (
              <Table<AllWeatherTrade>
                size="small"
                rowKey={(row) => `${row.code}-${row.action}`}
                columns={tradeColumns}
                dataSource={trades}
                pagination={false}
                scroll={{ x: 720 }}
              />
            ) : (
              <div className="record-empty-line">当日无成交</div>
            )}
          </Space>
        </Space>
      )}
    </Modal>
  );
}
