import { Tag, Typography } from 'antd';
import type {
  TodayPureAttackOverview,
  TodaySegment,
  TodayStrategySection,
} from '@pentad/api/types/today';
import HoldingsCard from './HoldingsCard';
import RebalanceCard from './RebalanceCard';
import StrategyPairCard, { StrategyPairCol } from './StrategyPairCard';
import { regimeText } from './allweatherView';

const PURE_ATTACK_NOTE =
  '强制宏观为牛、始终持有进攻组合（保留波动率、主题与拆分风控）；仅用于对照进攻端持仓，不代表全天候当前信号。';

/**
 * 今日页纯进攻对照：当前持仓与最近一次换仓。
 * 数据来自 strategy_* 表；盘中使用与全天候同批生成的 pure_attack_preview 快照。
 */
export default function PureAttackSection({
  section,
  segment,
  loading,
  error,
}: {
  section?: TodayPureAttackOverview;
  segment?: TodaySegment;
  loading?: boolean;
  error?: unknown;
}) {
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

  return (
    <StrategyPairCard
      title="纯进攻策略"
      tags={
        <>
          <Tag color="red" style={{ marginInlineEnd: 0 }}>
            强制牛市
          </Tag>
          <Tag color={regimeTagColor} style={{ marginInlineEnd: 0 }}>
            实际宏观 {regimeText(actualRegime)}
          </Tag>
        </>
      }
      note={
        <Typography.Text type="secondary">{PURE_ATTACK_NOTE}</Typography.Text>
      }
    >
      <StrategyPairCol>
        <HoldingsCard
          section={section?.official}
          preview={livePreview}
          segment={segment}
          loading={loading}
          error={error}
          titlePrefix="纯进攻 · "
          strategyTag={<Tag color="red">强制牛市</Tag>}
          strategyNote="纯进攻强制宏观为牛；实际宏观仅作展示，不代表全天候当前信号。"
        />
      </StrategyPairCol>
      <StrategyPairCol>
        <RebalanceCard
          section={section?.rebalance}
          strategy={strategySection}
          loading={loading}
          error={error}
          titlePrefix="纯进攻 · "
          strategyTag={<Tag color="red">强制牛市</Tag>}
        />
      </StrategyPairCol>
    </StrategyPairCard>
  );
}
