import { Alert, Card, Empty, Space, Tag, Tooltip, Typography } from 'antd';
import type { ReactNode } from 'react';
import type {
  TodayAllweatherPreview,
  TodayOfficial,
  TodayRebalanceSection,
  TodayStrategySection,
} from '@pentad/api/types/today';
import { fmtNum } from '@pentad/shared/format';
import {
  officialVerdict,
  pnlUnavailable,
  previewVerdict,
  reasonLabel,
  stateTagColor,
  stateText,
} from './allweatherView';
import MergedTable from './MergedTable';
import { buildMergedRows } from './mergedRows';

const KIND_LABEL: Record<string, string> = {
  scheduled: '轮动调仓',
  entry: '建仓/转攻',
  defense_switch: '防御切换',
  immediate: '即时换仓',
};

const KIND_COLOR: Record<string, string> = {
  scheduled: 'blue',
  entry: 'cyan',
  defense_switch: 'orange',
  immediate: 'purple',
};

const VERDICT_COLOR: Record<string, string> = {
  success: 'green',
  info: 'blue',
  warning: 'orange',
};

/** 今日操作结论做成紧凑标签，放在换仓卡标题旁；悬停仍可看原因与说明。 */
function verdictTag(strategy?: TodayStrategySection) {
  if (!strategy?.data) return null;
  const verdict =
    strategy.mode === 'preview'
      ? previewVerdict(strategy.data as TodayAllweatherPreview)
      : officialVerdict(strategy.data as TodayOfficial);
  const detail = (
    <>
      {reasonLabel(strategy.data)}
      <br />
      {verdict.detail}
    </>
  );
  return (
    <Tooltip title={detail}>
      <Tag color={VERDICT_COLOR[verdict.tone] ?? 'default'} style={{ marginInlineEnd: 0 }}>
        {verdict.title}
      </Tag>
    </Tooltip>
  );
}

function cardTitle(section: TodayRebalanceSection): string {
  const { mode, window } = section.data;
  if (mode === 'official_today') return '今日正式换仓 · 已落库';
  if (mode === 'simulated_today') {
    if (window.phase === 'execution_window') return '今日模拟换仓 · 换仓提示窗口';
    if (window.phase === 'closed_waiting') return '今日模拟换仓 · 待盘后确认';
    return '今日模拟换仓 · 实时计算';
  }
  if (mode === 'planned_today') {
    if (section.data.reason) return '今日轮动日 · 未执行换仓';
    if (window.phase === 'execution_window') return '今日轮动日 · 换仓提示窗口';
    if (window.phase === 'closed_waiting') return '今日轮动日 · 待盘后确认';
    return '今日轮动日 · 等待实时快照';
  }
  if (mode === 'latest_official') {
    return `最近一次换仓 · ${section.data.date ?? '—'}`;
  }
  return '换仓情况';
}

function phaseTag(section: TodayRebalanceSection) {
  const { mode, window } = section.data;
  if (window.phase === 'execution_window') {
    return <Tag color="gold">换仓提示窗口 {window.start}–{window.end}</Tag>;
  }
  if (window.phase === 'closed_waiting') {
    return <Tag color="orange">已收盘 · 待确认</Tag>;
  }
  if (window.phase === 'settled' && mode === 'official_today') {
    return <Tag color="green">已结算</Tag>;
  }
  if (window.phase === 'pre_window' && (mode === 'simulated_today' || mode === 'planned_today')) {
    return <Tag>{window.start} 后进入提示窗口</Tag>;
  }
  return null;
}

function statusAlert(section: TodayRebalanceSection) {
  const data = section.data;
  const { phase, start, end } = data.window;
  if (data.mode === 'simulated_today') {
    if (phase === 'execution_window') {
      return (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 10 }}
          message={`换仓提示窗口 ${start}–${end}`}
          description="请参考最新实时预估安排换仓；盘中预估不落库，收盘后以盘后结算为正式事实。"
        />
      );
    }
    if (phase === 'closed_waiting') {
      return (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 10 }}
          message="已收盘，等待盘后确认"
          description="当前展示盘中最后一次模拟结果；盘后结算完成后将自动切换为正式记录。"
        />
      );
    }
    return (
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 10 }}
        message="今日为轮动换仓日"
        description={`当前为实时模拟换仓；${start} 后进入换仓提示窗口，盘中结果不落库，收盘后以正式结算为准。`}
      />
    );
  }
  if (data.mode === 'planned_today') {
    if (data.reason) {
      return (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 10 }}
          message="今日为轮动日，本次未换仓"
          description={data.reason_text ?? data.reason}
        />
      );
    }
    if (phase === 'execution_window') {
      return (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 10 }}
          message={`换仓提示窗口 ${start}–${end}`}
          description="今日为轮动日，但尚未生成盘中换仓估算，请稍后刷新等待定时快照。"
        />
      );
    }
    if (phase === 'closed_waiting') {
      return (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 10 }}
          message="已收盘，等待盘后确认"
          description="今日为轮动日，盘后结算完成后将展示正式换仓结果。"
        />
      );
    }
    if (phase === 'settled') {
      return (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 10 }}
          message="今日为轮动日，本次未换仓"
          description="请查看当日正式记录的数据提示。"
        />
      );
    }
    return (
      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 10 }}
        message="今日为轮动日"
        description={`盘中实时快照尚未生成；${start} 后进入换仓提示窗口。`}
      />
    );
  }
  return null;
}

function emptyText(section: TodayRebalanceSection): string {
  const { mode } = section.data;
  if (mode === 'simulated_today') return '当前模拟换仓无成交';
  if (mode === 'official_today' || mode === 'latest_official') return '该次换仓无成交记录';
  return '暂无换仓记录';
}

/**
 * 今日页右卡：换仓情况。根据时间与数据状态区分：
 * 今日模拟换仓（不落库） / 今日正式换仓（已落库） / 最近一次正式换仓。
 * 正式/模拟换仓的完整收益与动作明细放在本卡，避免主策略卡重复展示。
 */
export default function RebalanceCard({
  section,
  strategy,
  loading,
  error,
  positionAmount,
  titlePrefix = '',
  strategyTag,
}: {
  section?: TodayRebalanceSection;
  strategy?: TodayStrategySection;
  loading?: boolean;
  error?: unknown;
  /** 仓位总金额；为空时不展示金额/整手测算列。 */
  positionAmount?: number | null;
  /** 卡片标题前缀，如“纯进攻 · ”；默认空字符串。 */
  titlePrefix?: string;
  /** 标题旁策略标签（如“强制牛市”），用于区分伴生策略。 */
  strategyTag?: ReactNode;
}) {
  if (error) {
    return <Alert type="error" showIcon message="换仓情况加载失败" description={String(error)} />;
  }
  if (!section) {
    return <Card size="small" title={`${titlePrefix}换仓情况`} loading={loading} />;
  }
  const data = section.data;
  const kind = data.rebalance_kind;
  const isSimulated = data.mode === 'simulated_today';
  const isOfficial = data.mode === 'official_today' || data.mode === 'latest_official';
  const isHistoricalOfficial = data.mode === 'latest_official' && !data.is_today;
  const hasRebalanceTable =
    data.mode === 'simulated_today' ||
    data.mode === 'official_today' ||
    data.mode === 'latest_official';
  const payload: TodayAllweatherPreview = {
    pnl: data.pnl,
    positions: data.positions,
    trades: data.trades,
  };
  const rows = buildMergedRows(payload, undefined, { isRebalance: true, segmentReturns: false });
  const unavailable = pnlUnavailable(data.pnl, null);
  const showSummary =
    hasRebalanceTable || Boolean(data.reason);

  return (
    <Card
      size="small"
      title={
        <Space wrap size={8}>
          <Typography.Text strong>{titlePrefix}{cardTitle(section)}</Typography.Text>
          {strategyTag}
          {verdictTag(strategy)}
          {isOfficial ? <Tag color="green">已落库</Tag> : null}
          {isSimulated ? <Tag color="orange">实时模拟 · 不落库</Tag> : null}
          {data.mode === 'planned_today' && section.source === 'preview' ? (
            <Tag color="orange">盘中快照 · 不落库</Tag>
          ) : null}
          {data.mode === 'planned_today' && section.source === 'calendar' ? <Tag>等待快照</Tag> : null}
          {kind ? <Tag color={KIND_COLOR[kind] ?? 'default'}>{KIND_LABEL[kind] ?? kind}</Tag> : null}
          {phaseTag(section)}
        </Space>
      }
      extra={
        <Typography.Text type="secondary">
          {data.date ? `${data.date}${isOfficial ? '' : ' 换仓日'}` : ''}
          {section.as_of ? ` · ${section.as_of}` : ''}
        </Typography.Text>
      }
    >
      {statusAlert(section)}
      {data.mode === 'empty' ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText(section)} />
      ) : (
        <>
          {showSummary && (
            <Space wrap size={16} style={{ marginBottom: 10, fontSize: 12 }}>
              {data.state_before || data.state ? (
                <span>
                  换仓前{' '}
                  <Tag color={stateTagColor(data.state_before)}>{stateText(data.state_before)}</Tag>
                  → 换仓后{' '}
                  <Tag color={stateTagColor(data.state)}>{stateText(data.state)}</Tag>
                </span>
              ) : null}
              {data.reason_text ? <span>原因 {data.reason_text}</span> : null}
              {data.trade_count > 0 ? <span>交易 {data.trade_count} 笔</span> : null}
              {data.nav != null ? <span>净值 {fmtNum(data.nav, 4)}</span> : null}
            </Space>
          )}
          {hasRebalanceTable ? (
            <MergedTable
              rows={rows}
              isRebalance
              showAction
              showSegment={false}
              blocked={false}
              unavailable={unavailable}
              priceLabel="收盘"
              dayLabel={isHistoricalOfficial ? '换仓日涨跌' : '当日涨跌'}
              positionsCount={data.positions.length}
              cashWeight={data.cash_weight}
              cashWeightStart={data.cash_weight_start}
              contributionSum={data.contribution_sum}
              dayReturn={data.day_return}
              turnover={data.turnover}
              positionAmount={positionAmount}
            />
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次未产生换仓交易" />
          )}
          <Typography.Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
            {isSimulated
              ? '盘中定时快照模拟，不作为落库事实；正式结果以收盘后盘后确认为准。'
              : data.mode === 'planned_today'
                ? '今日尚无可执行的换仓结果；正式持仓与最近换仓见左侧及历史记录。'
                : isHistoricalOfficial
                  ? `正式换仓记录${data.date ? `（${data.date}）` : ''}；当日涨跌与贡献为换仓日当天行情，不代表今日实时涨跌。`
                  : `正式换仓记录${data.date ? `（${data.date}）` : ''}。`}
          </Typography.Text>
        </>
      )}
    </Card>
  );
}
