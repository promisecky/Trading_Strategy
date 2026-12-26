import {
  Alert,
  Card,
  Col,
  DatePicker,
  Empty,
  Input,
  Row,
  Segmented,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import dayjs from 'dayjs';
import { useMemo, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type {
  DefenseCandidate,
  RankingFactorDetail,
  RankingMarketSplitFact,
  RankingRow,
  RankingRunRow,
  RankingSplitHit,
  RankingSplitRiskDay,
  RankingStrategy,
} from '@pentad/api/types';
import { fmtNum, fmtPct } from '@pentad/shared/format';
import FactorDetailTable from '@pentad/shared/ranking/FactorDetailTable';
import { defenseFactors } from '@pentad/shared/ranking/defenseFactors';
import { useRankingFactors, useRankingMeta, useRankingPage, useRankingRuns } from '@pentad/features/rankings/useRankings';

const STRATEGY_LABEL: Record<RankingStrategy, string> = {
  attack: '进攻策略',
  defense: '防御策略',
};

const STRATEGY_OPTIONS = [
  { label: '进攻策略', value: 'attack' },
  { label: '防御策略', value: 'defense' },
];

const RUN_STATUS_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: '有排名', value: 'ok' },
  { label: '空候选', value: 'empty' },
  { label: '失败', value: 'failed' },
];

const DEFENSE_STATUS: Record<string, { text: string; color: string }> = {
  selected: { text: '入选', color: 'green' },
  top3_full: { text: '满额', color: 'default' },
  ma60_below: { text: '水下', color: 'orange' },
  corr: { text: '相关', color: 'blue' },
  candidate: { text: '候选', color: 'default' },
};

function statusTag(status: string | null, neutral: boolean) {
  if (neutral) return <Tag color="orange">样本不足</Tag>;
  const meta = status ? DEFENSE_STATUS[status] : undefined;
  return meta ? <Tag color={meta.color}>{meta.text}</Tag> : <Tag>{status ?? '—'}</Tag>;
}

function runStatusTag(row: RankingRunRow) {
  const tag =
    row.status === 'ok' ? (
      <Tag color="green">已计算</Tag>
    ) : row.status === 'empty' ? (
      <Tag color="orange">空候选</Tag>
    ) : (
      <Tag color="red">失败</Tag>
    );
  return row.error ? <Tooltip title={row.error}>{tag}</Tooltip> : tag;
}

function splitHitSummary(hit: RankingSplitHit): string {
  if (hit.kind === 'board') {
    const industries = hit.hit_industry_labels?.length
      ? hit.hit_industry_labels.join('、')
      : '—';
    return `小宽基联动·${hit.label}（关联 ${industries}）`;
  }
  const exposure =
    hit.exposure != null ? `，暴露 ${Math.round(hit.exposure * 100)}%` : '';
  return `行业·${hit.label}${exposure}`;
}

function splitHitWindow(hit: RankingSplitHit): string {
  const dates = hit.event_dates.length ? hit.event_dates.join('、') : '—';
  const range = hit.active_until
    ? `${hit.active_from ?? '—'} ~ ${hit.active_until}`
    : '—';
  const remaining = hit.remaining_days != null ? `，剩余 ${hit.remaining_days} 交易日` : '';
  return `事件 ${dates}；生效窗口 ${range}${remaining}`;
}

function SplitRiskDayPanel({
  data,
  market,
}: {
  data?: RankingSplitRiskDay | null;
  market?: RankingMarketSplitFact | null;
}) {
  if (!data && !market) return null;
  const hasActive = Boolean(
    data && (data.active_industries.length > 0 || data.active_boards.length > 0),
  );
  const wouldItems = data?.bear_market
    ? [
        ...data.would_be_industries.map(
          (item) =>
            `行业·${item.label}（事件 ${item.event_dates.join('、') || '—'}；生效窗口 ${
              item.active_from ?? '—'
            } ~ ${item.active_until ?? '—'}，剩余 ${item.remaining_days ?? '—'} 交易日；扣 ${item.penalty.toFixed(2)}）`,
        ),
        ...data.would_be_boards.map(
          (item) =>
            `小宽基·${item.label}（关联 ${
              item.hit_industry_labels.join('、') || '—'
            }；事件 ${item.event_dates.join('、') || '—'}；生效窗口 ${
              item.active_from ?? '—'
            } ~ ${item.active_until ?? '—'}，剩余 ${item.remaining_days ?? '—'} 交易日；扣 ${item.penalty.toFixed(2)}）`,
        ),
      ]
    : [];
  return (
    <div
      style={{
        border: '1px solid var(--pentad-border)',
        borderRadius: 8,
        padding: '10px 12px',
        marginBottom: 12,
      }}
    >
      <Space direction="vertical" size={6} style={{ width: '100%' }}>
        <Space size={8} wrap>
          <Typography.Text strong style={{ fontSize: 13 }}>
            当日因子与拆分风险
          </Typography.Text>
          {data?.bear_market ? (
            <Tag color="red" style={{ marginInlineEnd: 0 }}>
              risk_condition=1 · 熊市清空
            </Tag>
          ) : hasActive ? (
            <Tag color="orange" style={{ marginInlineEnd: 0 }}>
              拆分降权生效中
            </Tag>
          ) : (
            <Tag style={{ marginInlineEnd: 0 }}>无生效拆分降权</Tag>
          )}
          <Typography.Text style={{ fontSize: 12, color: 'var(--pentad-text-secondary)' }}>
            拆分降权 T+1 起 40 个交易日固定 -0.20；到期或熊市信号日直接失效，次日风险解除且窗口未满会恢复
          </Typography.Text>
        </Space>
        {market ? (
          <Typography.Text style={{ fontSize: 12 }}>
            全市场20日拆分 ETF：{market.split_etf_count_20d} 只（事实日 {market.fact_date}，T-1；事件{' '}
            {market.split_event_count_20d} 次；市场级扣分 {market.penalty.toFixed(2)}，全市场同值不改名次）
          </Typography.Text>
        ) : null}
        {data?.bear_market ? (
          <Typography.Text style={{ fontSize: 12 }}>
            {wouldItems.length
              ? `若忽略熊市过滤，原本生效：${wouldItems.join('；')}；当日按规则清空不扣分`
              : '当日无原本生效的拆分风险'}
          </Typography.Text>
        ) : hasActive && data ? (
          <Space direction="vertical" size={3}>
            {data.active_industries.map((item) => (
              <Typography.Text key={`industry-${item.industry}`} style={{ fontSize: 12 }}>
                行业·{item.label}：事件 {item.event_dates.join('、')}；生效窗口{' '}
                {item.active_from ?? '—'} ~ {item.active_until ?? '—'}（剩余{' '}
                {item.remaining_days ?? '—'} 交易日），扣 {item.penalty.toFixed(2)}
              </Typography.Text>
            ))}
            {data.active_boards.map((item) => (
              <Typography.Text key={`board-${item.board}`} style={{ fontSize: 12 }}>
                小宽基·{item.label}：关联 {item.hit_industry_labels.join('、') || '—'}；事件{' '}
                {item.event_dates.join('、')}；生效窗口 {item.active_from ?? '—'} ~{' '}
                {item.active_until ?? '—'}（剩余 {item.remaining_days ?? '—'} 交易日），扣{' '}
                {item.penalty.toFixed(2)}
              </Typography.Text>
            ))}
          </Space>
        ) : (
          <Typography.Text style={{ fontSize: 12, color: 'var(--pentad-text-secondary)' }}>
            当日无行业/小宽基拆分降权（无行业处于 T+1~T+40 窗口）。
          </Typography.Text>
        )}
        <Typography.Text style={{ fontSize: 11, color: 'var(--pentad-text-secondary)' }}>
          进攻排名使用：6 个截面因子 + 高位高波惩罚 + 行业/小宽基拆分降权 + 全市场20日拆分ETF市场级因子；
          展开任意 ETF 查看逐项原始值、截面分、权重和贡献。
        </Typography.Text>
      </Space>
    </div>
  );
}

interface ViewProps {
  strategy: RankingStrategy;
  params: URLSearchParams;
  update: (patch: Record<string, string | null>) => void;
}

/** 运维 · 每日排名：先按日期列出运行槽位，点日期进入当日排名明细。 */
export default function Rankings() {
  const [params, setParams] = useSearchParams();
  const strategy: RankingStrategy = params.get('strategy') === 'defense' ? 'defense' : 'attack';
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
    <RankingDetail strategy={strategy} date={date} params={params} update={update} />
  ) : (
    <RankingDates strategy={strategy} params={params} update={update} />
  );
}

function RankingDates({ strategy, params, update }: ViewProps) {
  const rpage = Math.max(1, Number(params.get('rpage') || '1') || 1);
  const rpageSize = Math.min(200, Math.max(10, Number(params.get('rpage_size') || '50') || 50));
  const statusParam = params.get('rstatus');
  const rstatus = statusParam && ['ok', 'empty', 'failed'].includes(statusParam) ? statusParam : null;

  const meta = useRankingMeta(strategy);
  const runs = useRankingRuns({ strategy, page: rpage, pageSize: rpageSize, status: rstatus });
  const latest = meta.data?.latest_day;

  const columns: ColumnsType<RankingRunRow> = useMemo(
    () => [
      {
        title: '日期',
        dataIndex: 'signal_date',
        width: 120,
        render: (value: string) => <Typography.Link>{value}</Typography.Link>,
      },
      {
        title: '状态',
        dataIndex: 'status',
        width: 92,
        render: (_: string, row) => runStatusTag(row),
      },
      {
        title: '候选数',
        dataIndex: 'rows_total',
        width: 90,
        align: 'right',
        render: (value: number) => value.toLocaleString(),
      },
      {
        title: '当日标的',
        dataIndex: 'universe',
        width: 96,
        align: 'right',
        render: (value: number | null) => (value == null ? '—' : value.toLocaleString()),
      },
      {
        title: 'T-1 份额日',
        dataIndex: 'shares_through',
        width: 110,
        render: (value: string | null) => value ?? '—',
      },
      { title: '规则版本', dataIndex: 'rule_version', width: 120 },
      {
        title: '耗时',
        dataIndex: 'duration_ms',
        width: 86,
        align: 'right',
        render: (value: number | null) => (value == null ? '—' : `${value} ms`),
      },
      {
        title: '生成时间',
        dataIndex: 'generated_at',
        width: 158,
        render: (value: string | null) => value ?? '—',
      },
    ],
    [],
  );

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title={`${STRATEGY_LABEL[strategy]} · 每日排名运行`}
        extra={<Typography.Text type="secondary">日期只读 ranking_run；点击日期查看当日明细</Typography.Text>}
      >
        {meta.data?.stale && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`排名事实落后：最新行情日 ${meta.data.latest_daily_date}，事实只到 ${meta.data.last_date}`}
            description="检查收盘链是否写入当天排名，或运行 ranking_backfill.py 补历史。"
          />
        )}
        {meta.data && meta.data.failed_days > 0 && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${meta.data.failed_days} 个交易日计算失败`}
            description="运行槽位已记录错误；查看 ranking_run.error 并重跑这些日期。"
          />
        )}
        {meta.data && meta.data.missing_days > 0 && (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${meta.data.missing_days} 个交易日未计算（覆盖 ${meta.data.days}/${meta.data.expected_days}）`}
            description="这些日期没有 ranking_run 运行记录；检查收盘链是否写入，或运行 ranking_backfill.py。"
          />
        )}
        {meta.data && meta.data.empty_days > 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 12 }}
            message={`有 ${meta.data.empty_days} 个交易日已计算但候选为空`}
            description="空候选是有效结果（例如早年防御池没有合格标的），已记录运行槽位，不算缺失。"
          />
        )}
        {meta.data && meta.data.days === 0 && meta.data.failed_days === 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 12 }}
            message="尚无排名运行记录"
            description="先运行 `scripts/ranking_backfill.py` 回填历史，或等待收盘链写入当天。"
          />
        )}
        <Row gutter={[16, 16]}>
          <Col xs={12} md={6}>
            <Statistic
              title="已计算交易日"
              value={meta.data?.days ?? 0}
              suffix={meta.data ? ` / ${meta.data.expected_days.toLocaleString('zh-CN')}` : ''}
            />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="空候选日" value={meta.data?.empty_days ?? 0} />
          </Col>
          <Col xs={12} md={6}>
            <Statistic
              title="未计算日"
              value={meta.data?.missing_days ?? 0}
              valueStyle={meta.data?.missing_days ? { color: '#cf1322' } : undefined}
            />
          </Col>
          <Col xs={12} md={6}>
            <Statistic title="最新候选数" value={latest?.rows ?? '—'} />
          </Col>
        </Row>
        <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0, fontSize: 12 }}>
          区间 {meta.data?.first_date ?? '—'} ~ {meta.data?.last_date ?? '—'} · 最新行情日{' '}
          {meta.data?.latest_daily_date ?? '—'} · T-1 份额日 {latest?.shares_through ?? '—'} · 规则{' '}
          {latest?.rule_versions.length ? latest.rule_versions.join('、') : '—'} · 最近运行{' '}
          {latest?.status ?? '—'}（{latest?.rows ?? 0} 行
          {latest?.duration_ms != null ? `，${latest.duration_ms} ms` : ''}） · 生成{' '}
          {latest?.generated_at ?? '—'}
          {latest?.qfq_revision && (
            <Tooltip title={`qfq_revision=${latest.qfq_revision}`}>
              <span style={{ marginLeft: 8, fontFamily: 'monospace' }}>
                · qfq …{latest.qfq_revision.slice(-6)}
              </span>
            </Tooltip>
          )}
        </Typography.Paragraph>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          每行都带当时使用的 T-1 份额日、qfq_revision 与规则版本，可回溯到计算时点。
        </Typography.Text>
      </Card>

      <Card
        title="运行日期"
        extra={<Typography.Text type="secondary">共 {runs.data?.total ?? 0} 个日期</Typography.Text>}
      >
        <Space wrap style={{ marginBottom: 12 }}>
          <Segmented
            value={strategy}
            options={STRATEGY_OPTIONS}
            onChange={(value) =>
              update({ strategy: String(value), rpage: '1', rstatus: null })
            }
          />
          <Segmented
            value={rstatus ?? 'all'}
            options={RUN_STATUS_OPTIONS}
            onChange={(value) =>
              update({ rstatus: value === 'all' ? null : String(value), rpage: '1' })
            }
          />
        </Space>
        {runs.error && (
          <Alert type="error" showIcon message={`运行日期加载失败：${String(runs.error)}`} style={{ marginBottom: 12 }} />
        )}
        <Table<RankingRunRow>
          rowKey="signal_date"
          size="small"
          loading={runs.isFetching}
          columns={columns}
          dataSource={runs.data?.rows ?? []}
          scroll={{ x: 880 }}
          onRow={(row) => ({
            onClick: () => update({ date: row.signal_date, page: null, q: null }),
            style: { cursor: 'pointer' },
          })}
          pagination={{
            current: rpage,
            pageSize: rpageSize,
            total: runs.data?.total ?? 0,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100', '200'],
            showTotal: (total) => `共 ${total} 个日期`,
            onChange: (nextPage, nextSize) =>
              update({ rpage: String(nextPage), rpage_size: String(nextSize) }),
          }}
          locale={{ emptyText: runs.isLoading ? '加载中…' : '该筛选下没有运行日期' }}
        />
      </Card>
    </Space>
  );
}

function RankingDetail({ strategy, date, params, update }: ViewProps & { date: string }) {
  const location = useLocation();
  const from = location.pathname + location.search;
  const page = Math.max(1, Number(params.get('page') || '1') || 1);
  const pageSize = Math.min(200, Math.max(10, Number(params.get('page_size') || '50') || 50));
  const q = params.get('q') || '';

  const [expanded, setExpanded] = useState<{ code: string; key: string } | null>(null);
  const data = useRankingPage({ strategy, date, page, pageSize, q });
  const ctx = data.data?.coverage;
  const neutral = strategy === 'attack' && ctx?.score_basis === 'neutral';
  // 展开状态带上 策略+日期：切换日期后旧展开自动失效，不需要 effect 里 setState。
  const expandKey = `${strategy}:${date}`;
  const expandedCode = expanded?.key === expandKey ? expanded.code : null;

  // 进入详情即预取当日因子明细（读模型缓存），展开行不再触发全市场重算。
  const factors = useRankingFactors(strategy, date);

  const back = () => update({ date: null, page: null, q: null });

  const renderDetail = (row: RankingRow) => {
    if (factors.isLoading) return <Spin size="small" />;
    if (factors.error) {
      return <Alert type="error" showIcon message={`因子明细加载失败：${String(factors.error)}`} />;
    }
    if (strategy === 'attack') {
      const detail = factors.data?.details[row.code] as RankingFactorDetail | undefined;
      const coreFactors = detail?.core_factors ?? [];
      if (!coreFactors.length) {
        return (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="该日该标的没有因子拆解：未进入评分池，或当日候选池低于截面样本下限"
          />
        );
      }
      return (
        <Space direction="vertical" size={6} style={{ width: '100%' }}>
          <Space size={20} wrap style={{ fontSize: 12 }}>
            <span>阶段：{detail?.stage_text ?? '—'}</span>
            <span>
              {detail?.board_label
                ? `宽基板块：${detail.board_label}`
                : `行业：${detail?.industry_label ?? detail?.industry ?? '—'}`}
            </span>
            {detail?.split_risk?.status === 'active' && detail.split_risk.hit ? (
              <span>
                拆分降权：-{fmtNum(detail.split_risk.hit.penalty, 2)}（
                {splitHitSummary(detail.split_risk.hit)}；{splitHitWindow(detail.split_risk.hit)}）
              </span>
            ) : detail?.split_risk?.status === 'bear_cleared' &&
              detail.split_risk.would_be_hit ? (
              <span>
                拆分降权：熊市清空（risk_condition=1 不扣分；原本命中{' '}
                {splitHitSummary(detail.split_risk.would_be_hit)}；{splitHitWindow(detail.split_risk.would_be_hit)}）
              </span>
            ) : detail?.split_risk ? (
              <span>拆分降权：未命中</span>
            ) : detail?.split_penalty ? (
              <span>
                拆分降权：-{fmtNum(detail.split_penalty, 2)}（
                {detail.split_kind === 'board'
                  ? '小宽基联动'
                  : `行业${detail.split_industry_label ? `·${detail.split_industry_label}` : ''}${detail.split_exposure != null ? `（暴露 ${Math.round(detail.split_exposure * 100)}%）` : ''}`}
                ）
              </span>
            ) : null}
            {detail?.market_split ? (
              <span>
                全市场20日拆分：{detail.market_split.split_etf_count_20d} 只（事实日{' '}
                {detail.market_split.fact_date}，T-1；市场级扣分 {detail.market_split.penalty.toFixed(2)}）
              </span>
            ) : null}
            <span>规则：{row.rule_version}</span>
            <span>份额截至：{row.shares_through ?? '—'}（T-1）</span>
            <span>评分池：{factors.data?.scored ?? ctx?.pool_size ?? '—'} 只</span>
          </Space>
          {neutral && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              当日候选池低于截面样本下限，六因子按中性 0 处理；原始值仍按因子定义展示。
            </Typography.Text>
          )}
          <FactorDetailTable
            factors={coreFactors}
            formula="策略分 = Σ(六个截面分 × 权重) - 高位高波惩罚 - 行业/小宽基拆分降权（T+1 起 40 交易日固定 0.20，行业优先不叠加；熊市 risk_condition=1 当日清空；到期后直接失效）- 全市场20日拆分ETF市场级扣分（T-1 事实，min(数量×0.01,0.10)，全市场同值只改总分不改同日名次）；原始值是因子输入，截面分是当日候选池内的相对位置。"
          />
        </Space>
      );
    }

    const candidate = factors.data?.details[row.code] as DefenseCandidate | undefined;
    if (!candidate) {
      return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该日该标的不在防御候选池" />;
    }
    return (
      <Space direction="vertical" size={6} style={{ width: '100%' }}>
        <Space size={20} wrap style={{ fontSize: 12 }}>
          <span>主题：{candidate.theme || '—'}</span>
          <span>20日成交额：{fmtNum(candidate.amount_yi, 2)} 亿</span>
          <span>波动率：{fmtPct(candidate.vol, 1)}</span>
          <span>120日回撤：{fmtPct(candidate.dd120, 1)}</span>
          <span>最大相关：{fmtNum(candidate.corr_max, 2)}</span>
          <span>状态：{candidate.status}</span>
        </Space>
        <FactorDetailTable
          factors={defenseFactors(candidate)}
          formula="防御分 = 五项截面分均值；截面分越高越好，和进攻策略分不是同一口径。"
        />
      </Space>
    );
  };

  const columns: ColumnsType<RankingRow> = useMemo(
    () => [
      { title: '排名', dataIndex: 'rank', width: 64, align: 'right' },
      {
        title: '代码',
        dataIndex: 'code',
        width: 92,
        render: (code: string) => (
          <Link to={etfDetailPath(code)} state={{ from }}>
            {code}
          </Link>
        ),
      },
      {
        title: '名称',
        dataIndex: 'name',
        width: 180,
        ellipsis: true,
        render: (name: string | null, row) => (
          <Link to={etfDetailPath(row.code)} state={{ from }}>
            {name ?? '—'}
          </Link>
        ),
      },
      {
        title: '策略分',
        dataIndex: 'score',
        width: 90,
        align: 'right',
        render: (value: number | null) => (neutral ? '—' : fmtNum(value, 4)),
      },
      {
        title: '状态',
        dataIndex: 'status',
        width: 84,
        render: (value: string | null) => statusTag(value, neutral),
      },
      ...(strategy === 'attack'
        ? [
            {
              title: (
                <Tooltip title="仅行业/小宽基拆分降权；全市场20日拆分因子见上方当日因子面板。">
                  <span>拆分</span>
                </Tooltip>
              ),
              key: 'split',
              width: 96,
              render: (_: unknown, row: RankingRow) => {
                const detail = factors.data?.details[row.code] as
                  | RankingFactorDetail
                  | undefined;
                const status = detail?.split_risk;
                if (!status) return <Typography.Text type="secondary">—</Typography.Text>;
                if (status.status === 'active' && status.hit) {
                  const label =
                    status.hit.kind === 'board'
                      ? `宽基 -${status.hit.penalty.toFixed(2)}`
                      : `行业 -${status.hit.penalty.toFixed(2)}`;
                  return (
                    <Tooltip
                      title={`${splitHitSummary(status.hit)}；${splitHitWindow(status.hit)}`}
                    >
                      <Tag color="volcano" style={{ marginInlineEnd: 0 }}>
                        {label}
                      </Tag>
                    </Tooltip>
                  );
                }
                if (status.status === 'bear_cleared' && status.would_be_hit) {
                  return (
                    <Tooltip
                      title={`risk_condition=1 熊市清空；原本命中 ${splitHitSummary(status.would_be_hit)}；${splitHitWindow(status.would_be_hit)}；当日不扣分`}
                    >
                      <Tag color="gold" style={{ marginInlineEnd: 0 }}>
                        熊市清空
                      </Tag>
                    </Tooltip>
                  );
                }
                return <Typography.Text type="secondary">—</Typography.Text>;
              },
            },
          ]
        : []),
      {
        title: 'T-1 份额日',
        dataIndex: 'shares_through',
        width: 110,
        render: (value: string | null) => value ?? '—',
      },
      { title: '规则版本', dataIndex: 'rule_version', width: 120 },
      {
        title: '生成时间',
        dataIndex: 'generated_at',
        width: 158,
        render: (value: string | null) => value ?? '—',
      },
    ],
    [neutral, from, factors.data, strategy],
  );

  return (
    <Card
      title={
        <Space wrap size={12}>
          <Typography.Link onClick={back}>← 返回日期列表</Typography.Link>
          <span>
            {STRATEGY_LABEL[strategy]} · {date}
          </span>
        </Space>
      }
      extra={
        <Typography.Text type="secondary">
          运行 {ctx?.status ?? '—'} · 候选 {ctx?.pool_size ?? '—'}
        </Typography.Text>
      }
    >
      <Space wrap style={{ marginBottom: 12 }}>
        <Segmented
          value={strategy}
          options={STRATEGY_OPTIONS}
          onChange={(value) => update({ strategy: String(value), page: '1', q: null })}
        />
        <DatePicker
          style={{ width: 160 }}
          allowClear={false}
          format="YYYY-MM-DD"
          placeholder="选择日期"
          value={date ? dayjs(date) : null}
          onChange={(value) => {
            if (value) update({ date: value.format('YYYY-MM-DD'), page: '1', q: null });
            else back();
          }}
        />
        <Input.Search
          key={q}
          allowClear
          defaultValue={q}
          placeholder="代码 / 名称"
          style={{ width: 200 }}
          onSearch={(value) => update({ q: value.trim() || null, page: '1' })}
        />
      </Space>
      <Typography.Text type="secondary" style={{ display: 'block', marginBottom: 12, fontSize: 12 }}>
        数据日 {date}
        {ctx?.shares_through ? ` · T-1 份额 ${ctx.shares_through}` : ''}
        {ctx?.universe != null ? ` · 当日标的 ${ctx.universe}` : ''}
        {ctx?.rule_versions.length ? ` · 规则 ${ctx.rule_versions.join('、')}` : ''}
        {ctx?.generated_at ? ` · 生成 ${ctx.generated_at}` : ''}
        {ctx?.duration_ms != null ? ` · ${ctx.duration_ms} ms` : ''}
      </Typography.Text>
      {strategy === 'attack' && (
        <SplitRiskDayPanel
          data={factors.data?.split_risk_day}
          market={factors.data?.market_split}
        />
      )}
      {ctx?.status === 'empty' ? (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="该日已计算，候选池为空"
          description="运行槽位已记录（0 行），不是未计算；没有可排名标的。"
        />
      ) : ctx?.status === 'failed' ? (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 12 }}
          message="该日计算失败"
          description={ctx.error ?? '查看 ranking_run.error 并重跑。'}
        />
      ) : (
        neutral && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 12 }}
            message={`当日候选池 ${ctx?.pool_size ?? '—'} 只，低于截面秩最低样本 ${ctx?.min_sample ?? 20} 只`}
            description="按 core8 规则，各因子按中性 0 处理，策略分全部为 0、排名无区分度；这是规则边界，不是数据缺失。"
          />
        )
      )}
      {data.error && (
        <Alert type="error" showIcon message={`排名加载失败：${String(data.error)}`} style={{ marginBottom: 12 }} />
      )}
      <Table<RankingRow>
        rowKey="code"
        size="small"
        loading={data.isFetching}
        columns={columns}
        dataSource={data.data?.rows ?? []}
        scroll={{ x: 1000 }}
        expandable={{
          expandedRowKeys: expandedCode ? [expandedCode] : [],
          onExpand: (isOpen, row) => setExpanded(isOpen ? { code: row.code, key: expandKey } : null),
          expandedRowRender: renderDetail,
          expandRowByClick: true,
        }}
        pagination={{
          current: page,
          pageSize,
          total: data.data?.total ?? 0,
          showSizeChanger: true,
          pageSizeOptions: ['20', '50', '100', '200'],
          showTotal: (total) => `共 ${total} 只`,
          onChange: (nextPage, nextSize) =>
            update({ page: String(nextPage), page_size: String(nextSize) }),
        }}
        locale={{
          emptyText: data.isLoading
            ? '加载中…'
            : ctx?.status === 'empty'
              ? '该日已计算，候选池为空'
              : ctx?.status === 'failed'
                ? '该日计算失败'
                : '该日没有排名运行记录（可能尚未回填或非交易日）',
        }}
      />
    </Card>
  );
}
