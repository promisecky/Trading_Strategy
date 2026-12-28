import { Button, Card, Space, Tag, Typography } from 'antd';
import { useState } from 'react';
import type {
  TodayPureAttackOverview,
  TodaySegment,
  TodayStrategySection,
} from '@pentad/api/types/today';
import HoldingsCard from './HoldingsCard';
import RebalanceCard from './RebalanceCard';
import StrategyPairCard, { StrategyPairCol } from './StrategyPairCard';
import { regimeText } from './allweatherView';

import { PEER_CONFIGS, type PeerVariant } from './peerConfigs';

/**
 * 今日页纯进攻对照：当前持仓与最近一次换仓。
 * 数据来自 strategy_* 表；盘中使用与全天候同批生成的 pure_attack_preview 快照。
 */
export default function PureAttackSection({
  variant = 'pure_attack',
  section,
  segment,
  loading,
  error,
  positionAmount,
}: {
  variant?: PeerVariant;
  section?: TodayPureAttackOverview;
  segment?: TodaySegment;
  loading?: boolean;
  error?: unknown;
  /** 仓位总金额；为空时不展示金额/整手测算列。 */
  positionAmount?: number | null;
}) {
  const cfg = PEER_CONFIGS[variant];

  const livePreview =
    section?.strategy.mode === 'preview' ? section.strategy.preview : null;
  const strategySection: TodayStrategySection | undefined = section
    ? {
        mode: section.strategy.mode,
        source: section.strategy.source,
        as_of: section.strategy.as_of,
        data: section.strategy.mode === 'preview' ? section.strategy.preview : section.official.data,
      }
    : undefined;
  const actualRegime = livePreview?.regime ?? section?.official.data?.regime ?? null;
  const regimeTagColor =
    actualRegime === 'bear' ? 'green' : actualRegime === 'bull' ? 'red' : 'default';
  const [open, setOpen] = useState(false);
  const STATE_TEXT: Record<string, string> = { attack: '进攻', defense: '防御', cash: '空仓' };
  const head = livePreview ?? section?.official?.data ?? null;
  const summary = (
    <Space wrap size={16} style={{ fontSize: 12 }}>
      <span>
        状态 <Tag color={cfg.forceColor} style={{ marginInlineEnd: 0 }}>{STATE_TEXT[head?.state ?? ''] ?? '—'}</Tag>
      </span>
      <span>净值 {head?.nav != null ? Number(head.nav).toFixed(4) : '—'}</span>
      <span>
        今日{' '}
        <span style={{ color: (head?.day_return ?? 0) > 0 ? '#cf1322' : (head?.day_return ?? 0) < 0 ? '#389e0d' : undefined }}>
          {head?.day_return != null ? `${head.day_return > 0 ? '+' : ''}${(head.day_return * 100).toFixed(2)}%` : '—'}
        </span>
      </span>
      <span>持仓 {(head?.positions ?? []).length} 只</span>
    </Space>
  );

  if (!open) {
    return (
      <Card
        size="small"
        title={
          <Space wrap size={6}>
            <Typography.Text strong>{cfg.title}</Typography.Text>
            <Tag color={cfg.forceColor} style={{ marginInlineEnd: 0 }}>{cfg.forceTag}</Tag>
            <Tag color={regimeTagColor} style={{ marginInlineEnd: 0 }}>实际宏观 {regimeText(actualRegime)}</Tag>
          </Space>
        }
        extra={
          <Button type="link" size="small" onClick={() => setOpen(true)}>
            展开
          </Button>
        }
      >
        {summary}
      </Card>
    );
  }

  return (
    <div>
      <div style={{ textAlign: 'right', marginBottom: 4 }}>
        <Button type="link" size="small" onClick={() => setOpen(false)}>
          收起 {cfg.title}
        </Button>
      </div>
    <StrategyPairCard
      title={cfg.title}
      tags={
        <>
          <Tag color={cfg.forceColor} style={{ marginInlineEnd: 0 }}>
            {cfg.forceTag}
          </Tag>
          <Tag color={regimeTagColor} style={{ marginInlineEnd: 0 }}>
            实际宏观 {regimeText(actualRegime)}
          </Tag>
        </>
      }
      note={
        <Typography.Text type="secondary">{cfg.note}</Typography.Text>
      }
    >
      <StrategyPairCol>
        <HoldingsCard
          section={section?.official}
          preview={livePreview}
          segment={segment}
          loading={loading}
          error={error}
          positionAmount={positionAmount}
          titlePrefix={cfg.prefix}
          strategyTag={<Tag color={cfg.forceColor}>{cfg.forceTag}</Tag>}
          strategyNote={cfg.strategyNote}
        />
      </StrategyPairCol>
      <StrategyPairCol>
        <RebalanceCard
          section={section?.rebalance}
          strategy={strategySection}
          loading={loading}
          error={error}
          positionAmount={positionAmount}
          titlePrefix={cfg.prefix}
          strategyTag={<Tag color={cfg.forceColor}>{cfg.forceTag}</Tag>}
        />
      </StrategyPairCol>
    </StrategyPairCard>
    </div>
  );
}
