import { Alert, Card, Col, Empty, Row, Space, Tag, Tooltip, Typography } from 'antd';
import type { ReactNode } from 'react';
import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import type { CoreFactor, DefenseCandidate } from '@pentad/api/types';
import type {
  TodayRankingPayload,
  TodayRankingRow,
  TodayCalendar,
  TodayRankingsSection,
  TodaySegment,
  TodaySnapshot,
} from '@pentad/api/types/today';
import { DATA_LIBRARY_PATH, DOCS_PATH } from '@pentad/app/routes';
import ExpandedKline from '@pentad/features/etfs/kline/ExpandedKline';
import FactorDetailTable from '@pentad/shared/ranking/FactorDetailTable';
import StrategyRankingCard, {
  type RankingHeldChip,
  type RankingRowBase,
} from '@pentad/shared/ranking/StrategyRankingCard';
import { defenseFactors } from '@pentad/shared/ranking/defenseFactors';
import { fmtNum } from '@pentad/shared/format';

interface AttackFactRow extends RankingRowBase {
  stage?: string | null;
  reasonText?: string | null;
  factors?: CoreFactor[] | null;
  selected?: boolean;
  heldWeight?: number | null;
}

interface DefenseFactRow extends RankingRowBase {
  candidate: DefenseCandidate;
  down_capture: number | null;
  down_excess: number | null;
  heldWeight?: number | null;
}

const ATTACK_FORMULA =
  '策略分 = Σ(六个截面分 × 权重) - 高位高波惩罚 - 拆分风险惩罚（行业暴露≥30% 命中 / 小宽基联动 0.20，大宽基不参与）；截面分是当日候选池内的相对位置，不是收益预测。';
const DEFENSE_FORMULA = '防御分 = 五项截面分均值；截面分越高越好，和进攻策略分不是同一口径。';
/** 旧快照没有 corr_cap 时的展示兜底；防御规则上限当前为 0.80。 */
const CORR_CAP_FALLBACK = 0.8;

interface SegmentDisplay {
  label?: string;
  meta: string;
  returnFor: (code: string, row: TodayRankingRow) => number | null;
}

/**
 * 排名行区间涨跌：有更新的排名行情时按最近换仓日现价重算当前段；
 * 否则回落正式段数据，最新正式日刚换仓时把上一段明确标为“上段涨跌”。
 */
function buildSegmentDisplay(
  segment: TodaySegment | undefined,
  snapshot: TodaySnapshot<TodayRankingPayload> | null,
): SegmentDisplay {
  if (!segment?.start_date) return { meta: '', returnFor: () => null };
  const snapshotDate = snapshot?.trade_date ?? null;
  if (snapshotDate && segment.end_date && snapshotDate > segment.end_date) {
    const startDate = segment.mode === 'closed' ? segment.end_date : segment.start_date;
    const baseKey = segment.mode === 'closed' ? 'close_end' : 'close_start';
    return {
      label: '本段涨跌',
      meta: startDate ? ` · 区间 ${startDate}→${snapshotDate}` : '',
      returnFor: (code, row) => {
        const base = segment.by_code[code]?.[baseKey];
        const price = row.quote?.price ?? row.last_close;
        if (base == null || base === 0 || price == null) return null;
        return price / base - 1;
      },
    };
  }
  if (segment.mode === 'closed') {
    return {
      label: '上段涨跌',
      meta: ` · 上段区间 ${segment.start_date}→${segment.end_date}`,
      returnFor: (code) => segment.by_code[code]?.return ?? null,
    };
  }
  if ((segment.trading_days ?? 0) >= 1) {
    return {
      label: '本段涨跌',
      meta: ` · 区间 ${segment.start_date}→${segment.end_date}`,
      returnFor: (code) => segment.by_code[code]?.return ?? null,
    };
  }
  return { meta: '', returnFor: () => null };
}

const SOURCE_META: Record<string, { text: string; color: string }> = {
  intraday: { text: '盘中排名', color: 'processing' },
  settled: { text: '正式排名', color: 'green' },
  mixed: { text: '部分盘中', color: 'gold' },
  missing: { text: '排名缺失', color: 'red' },
};

function toDefenseCandidate(row: TodayRankingRow): DefenseCandidate {
  return {
    rank: row.rank ?? 0,
    code: row.code,
    name: row.name ?? null,
    theme: row.theme ?? '',
    score: row.score ?? 0,
    prev_rank: row.prev_rank ?? null,
    corr_with: row.corr_with ?? null,
    score_parts: row.score_parts ?? undefined,
    last_pct: row.last_pct ?? null,
    down_capture: row.down_capture ?? 0,
    down_excess: row.down_excess ?? 0,
    beta: row.beta ?? 0,
    vol: row.vol ?? 0,
    dd120: row.dd120 ?? 0,
    amount_yi: row.amount_yi ?? 0,
    corr_max: row.corr_max ?? 0,
    selected: Boolean(row.selected),
    status: row.status ?? '',
    status_kind: row.status_kind ?? undefined,
  };
}

function snapshotMeta(
  snapshot: TodaySnapshot<TodayRankingPayload> | null,
  label: string,
  count: number,
): string {
  if (!snapshot) return '暂无排名快照';
  return `数据日 ${snapshot.trade_date} · 采集于 ${snapshot.snapshot_at} · ${label} ${count} 只`;
}

/** 兼容旧 payload：没有 status_kind 时按后端状态文案归类。 */
function defenseStatusKind(candidate: DefenseCandidate): string {
  if (candidate.status_kind) return candidate.status_kind;
  if (candidate.status === 'MA60 水下') return 'ma60_below';
  if (candidate.status === 'top3 已满') return 'top3_full';
  if (candidate.status?.startsWith('相关性')) return 'corr';
  if (candidate.selected) return 'selected';
  return 'candidate';
}

function correlatedText(
  candidate: DefenseCandidate,
  cap: number,
  names: Map<string, string | null>,
): string {
  if (!candidate.corr_with) {
    return candidate.selected
      ? '首个入选标的没有已选比较对象，记 0。'
      : '暂无已选比较对象。';
  }
  const name = names.get(candidate.corr_with);
  return `与已选 ${candidate.corr_with}${name ? ` ${name}` : ''} 的 120 日最大正相关 ${fmtNum(
    candidate.corr_max,
    3,
  )}；上限 ${fmtNum(cap, 2)}。`;
}

function defenseStatusMeta(
  candidate: DefenseCandidate,
  cap: number,
  names: Map<string, string | null>,
): { text: string; color: string; title: string } {
  const kind = defenseStatusKind(candidate);
  if (kind === 'selected') {
    return {
      text: '入选',
      color: 'green',
      title: `进入防御篮子 top3；${correlatedText(candidate, cap, names)}`,
    };
  }
  if (kind === 'corr') {
    return {
      text: '相关',
      color: 'orange',
      title: `${correlatedText(candidate, cap, names)} 按相关性去重跳过。`,
    };
  }
  if (kind === 'ma60_below') {
    return {
      text: '水下',
      color: 'blue',
      title: 'MA60 水下：收盘价低于自身 MA60，选 top3 时跳过；不影响防御分排名。',
    };
  }
  if (kind === 'top3_full') {
    return {
      text: '满额',
      color: 'default',
      title: 'top3 已满；后续候选不再入选。',
    };
  }
  return {
    text: '候选',
    color: 'default',
    title: '通过硬底线，但未进入 top3。',
  };
}

function AttackDetail({
  row,
  rebalanceDate,
}: {
  row: AttackFactRow;
  rebalanceDate?: string | null;
}) {
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        阶段：{row.stage ?? '—'} · {row.reasonText ?? '暂无因子拆解（未进入评分池）'}
      </Typography.Text>
      <FactorDetailTable factors={row.factors ?? []} formula={ATTACK_FORMULA} />
      <ExpandedKline code={row.code} nodeDate={rebalanceDate} showHolding={false} />
    </Space>
  );
}

function DefenseDetail({
  row,
  cap,
  names,
  rebalanceDate,
}: {
  row: DefenseFactRow;
  cap: number;
  names: Map<string, string | null>;
  rebalanceDate?: string | null;
}) {
  const candidate = row.candidate;
  const status = defenseStatusMeta(candidate, cap, names);
  const correlatedName = candidate.corr_with ? names.get(candidate.corr_with) : null;
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Space size={20} wrap style={{ fontSize: 12 }}>
        <span>主题：{row.theme ?? '—'}</span>
        <span>
          最大相关：
          {candidate.corr_with
            ? `${candidate.corr_with}${correlatedName ? ` ${correlatedName}` : ''} · ${fmtNum(
                candidate.corr_max,
                3,
              )} / 上限 ${fmtNum(cap, 2)}`
            : '—'}
        </span>
        <span>
          状态：
          <Tooltip title={status.title}>
            <Tag color={status.color}>{status.text}</Tag>
          </Tooltip>
        </span>
        <span>最新成交额：{fmtNum(candidate.amount_yi, 2)} 亿</span>
      </Space>
      <FactorDetailTable factors={defenseFactors(candidate)} formula={DEFENSE_FORMULA} />
      <ExpandedKline code={row.code} nodeDate={rebalanceDate} showHolding={false} />
    </Space>
  );
}

/** 当前排名：优先展示当日盘中快照，缺失时回退到最近正式排名。 */
export default function RankingsSection({
  section,
  segment,
  calendar,
  held,
  loading,
  error,
}: {
  section?: TodayRankingsSection;
  segment?: TodaySegment;
  calendar?: TodayCalendar;
  held?: RankingHeldChip[];
  loading?: boolean;
  error?: unknown;
}) {
  const attackSnapshot = section?.attack ?? null;
  const defenseSnapshot = section?.defense ?? null;
  const attackPayload = attackSnapshot?.payload;
  const defensePayload = defenseSnapshot?.payload;
  const attackSegment = useMemo(
    () => buildSegmentDisplay(segment, attackSnapshot),
    [segment, attackSnapshot],
  );
  const defenseSegment = useMemo(
    () => buildSegmentDisplay(segment, defenseSnapshot),
    [segment, defenseSnapshot],
  );
  const isRebalanceDay = Boolean(calendar?.is_rebalance_day);
  const isEntryDay = Boolean(calendar?.is_entry_day);
  const nextRebalanceDate = calendar?.next_rebalance_date ?? null;

  const heldWeights = useMemo(() => {
    const map = new Map<string, number | null>();
    for (const item of held ?? []) map.set(item.code, item.weight ?? null);
    return map;
  }, [held]);

  const attackRows = useMemo<AttackFactRow[]>(() => {
    return (attackPayload?.rows ?? [])
      .map((row) => ({
        rank: row.attack_rank ?? null,
        code: row.code,
        name: row.name ?? null,
        score: row.attack_score ?? null,
        pct: row.quote?.pct ?? row.last_pct ?? null,
        segmentPct: attackSegment.returnFor(row.code, row),
        status: row.selected ? 'selected' : 'candidate',
        prevRank: row.prev_rank ?? null,
        currentRank: row.attack_rank ?? null,
        theme: row.theme ?? null,
        isHeld: row.held ?? heldWeights.has(row.code),
        heldWeight: row.held_weight ?? heldWeights.get(row.code) ?? null,
        selected: Boolean(row.selected),
        stage: row.stage ?? null,
        reasonText: row.reason_text ?? null,
        factors: row.core_factors ?? null,
      }))
      .sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999) || a.code.localeCompare(b.code));
  }, [attackPayload, attackSegment, heldWeights]);

  const defenseRows = useMemo<DefenseFactRow[]>(() => {
    return (defensePayload?.rows ?? [])
      .map((row) => ({
        rank: row.rank ?? null,
        code: row.code,
        name: row.name ?? null,
        score: row.score ?? null,
        pct: row.quote?.pct ?? row.last_pct ?? null,
        segmentPct: defenseSegment.returnFor(row.code, row),
        status: row.selected ? 'selected' : 'candidate',
        prevRank: row.prev_rank ?? null,
        currentRank: row.rank ?? null,
        theme: row.theme ?? null,
        isHeld: row.held ?? heldWeights.has(row.code),
        heldWeight: row.held_weight ?? heldWeights.get(row.code) ?? null,
        candidate: toDefenseCandidate(row),
        down_capture: row.down_capture ?? null,
        down_excess: row.down_excess ?? null,
      }))
      .sort((a, b) => (a.rank ?? 9999) - (b.rank ?? 9999) || a.code.localeCompare(b.code));
  }, [defensePayload, defenseSegment, heldWeights]);

  const corrCap = defensePayload?.corr_cap ?? CORR_CAP_FALLBACK;
  const defenseNameByCode = useMemo(
    () => new Map(defenseRows.map((row) => [row.code, row.name])),
    [defenseRows],
  );
  const defenseSelectedCount = defenseRows.filter((row) => row.candidate.selected).length;
  const defenseHeldCount = defenseRows.filter((row) => row.isHeld).length;
  const defenseCorrSkipped = defenseRows.filter(
    (row) => defenseStatusKind(row.candidate) === 'corr',
  ).length;
  const attackSelectedCount = attackRows.filter((row) => row.selected).length;
  const attackHeldCount = attackRows.filter((row) => row.isHeld).length;
  const attackOverlap = attackRows.filter((row) => row.isHeld && row.selected).length;

  const heldTagTitle = (weight?: number | null): string =>
    weight == null
      ? '当前正式持仓；来自最近一次正式记录。'
      : `当前正式持仓 · 权重 ${fmtNum(weight * 100, 2)}%；来自最近一次正式记录。`;

  const selectedTargetTitle = (target: string): string => {
    if (isRebalanceDay) {
      return `按今日排名的${target}；今日为轮动日，收盘结算后按名单换仓。`;
    }
    const next = nextRebalanceDate ? `下次轮动 ${nextRebalanceDate}；` : '';
    return `按今日排名的${target}；${next}今日非轮动日，仅作提前观察，不会按名单换仓（触发防御切换/偶数建仓等规则时以策略卡结论为准）。`;
  };

  const renderAttackStatus = (row: AttackFactRow): ReactNode => {
    if (!row.isHeld && !row.selected) {
      return <Typography.Text type="secondary">—</Typography.Text>;
    }
    return (
      <Space size={4} wrap>
        {row.isHeld && (
          <Tooltip title={heldTagTitle(row.heldWeight)}>
            <Tag color="blue" style={{ marginInlineEnd: 0 }}>持仓</Tag>
          </Tooltip>
        )}
        {row.selected && (
          <Tooltip title={selectedTargetTitle('进攻目标名单（持有前 15 名保留，空位按排名补足至 top5）')}>
            <Tag color="green" style={{ marginInlineEnd: 0 }}>入选</Tag>
          </Tooltip>
        )}
      </Space>
    );
  };

  const renderDefenseStatus = (row: DefenseFactRow) => {
    const meta = defenseStatusMeta(row.candidate, corrCap, defenseNameByCode);
    const title = row.candidate.selected
      ? `${meta.title} ${selectedTargetTitle('防御篮子 top3')}`
      : meta.title;
    return (
      <Space size={4} wrap>
        {row.isHeld && (
          <Tooltip title={heldTagTitle(row.heldWeight)}>
            <Tag color="blue" style={{ marginInlineEnd: 0 }}>持仓</Tag>
          </Tooltip>
        )}
        <Tooltip title={title}>
          <Tag color={meta.color} style={{ marginInlineEnd: 0 }}>{meta.text}</Tag>
        </Tooltip>
      </Space>
    );
  };

  const attackProgress = attackPayload ? (
    <Space wrap size={6}>
      <Tag color="green">入选 {attackSelectedCount} 只</Tag>
      <Tag color="blue">榜内持仓 {attackHeldCount} 只</Tag>
      <Tag>入选重合 {attackOverlap} 只</Tag>
    </Space>
  ) : null;

  const defenseRankTone = (row: DefenseFactRow) => {
    const kind = defenseStatusKind(row.candidate);
    if (kind === 'selected') return 'green';
    if (kind === 'corr') return 'orange';
    if (kind === 'ma60_below') return 'blue';
    return 'blue';
  };

  const defenseProgress = defensePayload ? (
    <Space wrap size={6}>
      <Tag color="green">入选 {defenseSelectedCount} 只</Tag>
      <Tag color="blue">榜内持仓 {defenseHeldCount} 只</Tag>
      <Tag>候选 {defensePayload.scored ?? defenseRows.length} 只</Tag>
      {defenseCorrSkipped > 0 && <Tag color="orange">相关性跳过 {defenseCorrSkipped} 只</Tag>}
      <Tag>相关性上限 {fmtNum(corrCap, 2)}</Tag>
      {defensePayload.liquidity_cutoff_yi != null && (
        <Tag>流动性 ≥ {fmtNum(defensePayload.liquidity_cutoff_yi, 3)} 亿</Tag>
      )}
    </Space>
  ) : null;

  const defenseFooter = (
    <>
      防御分降序 → MA60 水下/高相关跳过 → top3；相关性是分散约束，不是收益预测。
      <Link to={`${DATA_LIBRARY_PATH}/rankings`} style={{ marginLeft: 6, color: 'var(--pentad-blue)' }}>
        完整排名 →
      </Link>
    </>
  );

  const attackFooter = (
    <>
      快照事实，不是买入节点；展开行看六因子与近 120 根 K 线。
      <Link to={`${DATA_LIBRARY_PATH}/rankings`} style={{ marginLeft: 6, color: 'var(--pentad-blue)' }}>
        完整排名 →
      </Link>
    </>
  );

  const attackRankByCode = new Map(attackRows.map((row) => [row.code, row.rank]));
  const defenseRankByCode = new Map(defenseRows.map((row) => [row.code, row.rank]));
  const attackHeld = held?.map((item) => ({ ...item, rank: attackRankByCode.get(item.code) ?? null }));
  const defenseHeld = held?.map((item) => ({ ...item, rank: defenseRankByCode.get(item.code) ?? null }));

  /** 换仓竖线标记最近一次换仓日：最新结算日若为换仓日取区间终点，否则取区间起点。 */
  const latestRebalanceDate = segment
    ? segment.latest_day_was_rebalance
      ? segment.end_date
      : segment.start_date
    : null;

  if (error) {
    return <Alert type="error" showIcon message="当前排名加载失败" description={String(error)} />;
  }
  if (!section) {
    return (
      <Card size="small" title="当前排名" loading={loading}>
        <Empty description="暂无排名快照" />
      </Card>
    );
  }

  const fallbackSource = SOURCE_META[section.source] ?? SOURCE_META.missing;
  const attackSource = attackSnapshot
    ? (attackPayload?.live ? SOURCE_META.intraday : SOURCE_META.settled)
    : fallbackSource;
  const defenseSource = defenseSnapshot
    ? (defensePayload?.live ? SOURCE_META.intraday : SOURCE_META.settled)
    : fallbackSource;

  const nextHint = nextRebalanceDate
    ? `下次调仓 ${nextRebalanceDate}${
        calendar?.trading_days_to_rebalance != null
          ? `（还剩 ${calendar.trading_days_to_rebalance} 个交易日）`
          : ''
      }`
    : '';
  const entryHint = isEntryDay ? '今日为允许建仓/转攻的偶数日；' : '';
  const rebalanceNotice = isRebalanceDay
    ? `${entryHint}今日为轮动日（每 6 个交易日轮动，序号余 4）：「入选」即本次轮动的目标名单，收盘结算后生效；「持仓」为当前正式持仓。`
    : `今日非轮动日（每 6 个交易日轮动），轮动网格今天不换仓${
        nextHint ? `；${nextHint}` : ''
      }。${entryHint}「入选」是按今日排名的预备名单，仅作观察，不是今天要交易；牛转熊等防御切换例外以策略卡结论为准。`;

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert type="info" showIcon message={rebalanceNotice} />
      <Row gutter={[16, 16]}>
      <Col xs={24} xl={12} style={{ minWidth: 0 }}>
        <StrategyRankingCard<AttackFactRow>
          title={
            <Space size={4}>
              <span>进攻策略排名</span>
              <Link
                to={`${DOCS_PATH}/attack-factors`}
                style={{ fontSize: 12, fontWeight: 400, color: 'var(--pentad-blue)' }}
              >
                因子说明 →
              </Link>
            </Space>
          }
          tags={<Tag color={attackSource.color}>{attackSource.text}</Tag>}
          meta={
            attackSnapshot
              ? `数据日 ${attackSnapshot.trade_date} · 采集于 ${attackSnapshot.snapshot_at} · 评分池 ${
                  attackPayload?.scored ?? 0
                } / 全量 ${attackRows.length}${attackSegment.meta}`
              : '暂无排名快照'
          }
          rows={attackRows}
          totalLabel="全量"
          scoreLabel="策略分"
          rankTone={(row) => (row.rank == null ? 'default' : row.rank <= 5 ? 'gold' : 'blue')}
          segmentLabel={attackSegment.label}
          renderStatus={renderAttackStatus}
          progress={attackProgress}
          held={attackHeld}
          heldEmpty="当前为空仓"
          prevRankAvailable={Boolean(attackPayload?.prev_rank_available)}
          loading={loading}
          errorTitle="进攻策略排名加载失败"
          emptyText="暂无进攻排名快照"
          rowClassName={(row) => (row.isHeld ? 'ranking-row-held' : '')}
          expandedRowRender={(row) => (
            <AttackDetail row={row} rebalanceDate={latestRebalanceDate} />
          )}
          footer={attackFooter}
        />
      </Col>
      <Col xs={24} xl={12} style={{ minWidth: 0 }}>
        <StrategyRankingCard<DefenseFactRow>
          title={
            <Space size={4}>
              <span>防御策略排名</span>
              <Link
                to={`${DOCS_PATH}/defense-factors`}
                style={{ fontSize: 12, fontWeight: 400, color: 'var(--pentad-blue)' }}
              >
                因子说明 →
              </Link>
            </Space>
          }
          tags={
            <Space size={4}>
              <Tag color={defenseSource.color}>{defenseSource.text}</Tag>
              <Tag color="blue">候选池</Tag>
            </Space>
          }
          meta={`${snapshotMeta(defenseSnapshot, '候选池', defenseRows.length)}${defenseSegment.meta}`}
          rows={defenseRows}
          totalLabel="候选池"
          scoreLabel="防御分"
          rankTone={defenseRankTone}
          segmentLabel={defenseSegment.label}
          renderStatus={renderDefenseStatus}
          progress={defenseProgress}
          held={defenseHeld}
          heldEmpty="当前为空仓"
          prevRankAvailable={Boolean(defensePayload?.prev_rank_available)}
          loading={loading}
          errorTitle="防御策略排名加载失败"
          emptyText="暂无防御排名快照"
          rowClassName={(row) => (row.isHeld ? 'ranking-row-held' : '')}
          expandedRowRender={(row) => (
            <DefenseDetail
              row={row}
              cap={corrCap}
              names={defenseNameByCode}
              rebalanceDate={latestRebalanceDate}
            />
          )}
          footer={defenseFooter}
        />
      </Col>
      </Row>
    </Space>
  );
}
