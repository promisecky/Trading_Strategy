import { Space, Tag } from 'antd';
import DecisionPipelineCard from '@pentad/features/today/components/DecisionPipelineCard';
import HoldingsCard from '@pentad/features/today/components/HoldingsCard';
import MacroSnapshotCard from '@pentad/features/today/components/MacroSnapshotCard';
import PositionAmountBar from '@pentad/features/today/components/PositionAmountBar';
import PureAttackSection from '@pentad/features/today/components/PureAttackSection';
import RankingsSection from '@pentad/features/today/components/RankingsSection';
import RebalanceCard from '@pentad/features/today/components/RebalanceCard';
import StrategyDecisionCard from '@pentad/features/today/components/StrategyDecisionCard';
import StrategyPairCard, { StrategyPairCol } from '@pentad/features/today/components/StrategyPairCard';
import TodayStatusBar from '@pentad/features/today/components/TodayStatusBar';
import { usePositionAmount } from '@pentad/features/today/usePositionAmount';
import { useTodayContext, useTodayOverview } from '@pentad/features/today/useToday';

/**
 * 今日页按用户问题组织，而不是按接口组织：
 * 1. 现在是什么时段、看到的是哪类数据；
 * 2. 宏观环境（今天市场在什么温度、breadth 是否触发阈值）；
 * 3. 今天该做什么、组合怎样、盈亏从哪来、下次何时调仓；
 * 4. 全天候外卡内：当前实际持仓（随盘中快照盯市，换仓日仅展示换仓前持仓）与换仓情况（今日模拟/正式或最近一次换仓）左右并排；
 * 5. 纯进攻外卡内：强制牛市下的当前实际持仓与最近一次换仓，盘中随同批快照更新；
 * 6. 排名依据（常驻展示，与策略结论同屏对照）。
 */
export default function TodayData() {
  const overview = useTodayOverview();
  const context = useTodayContext();
  const data = overview.data;
  const calendar = data?.calendar;
  const segment = context.data?.segment;
  const [positionAmount, setPositionAmount] = usePositionAmount();

  const strategySection = data
    ? {
        mode: data.strategy.mode,
        source: data.strategy.source,
        as_of: data.strategy.as_of,
        data: data.strategy.mode === 'preview' ? data.strategy.preview : data.official.data,
        flips: data.strategy.flips,
      }
    : undefined;

  const held = data?.official.data?.positions?.map((position) => ({
    code: position.code,
    name: position.name,
    weight: position.weight,
  }));

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <TodayStatusBar
        status={data?.status}
        loading={overview.isLoading}
        error={overview.error}
      />
      <MacroSnapshotCard
        section={data?.macro}
        loading={overview.isLoading}
        error={overview.error}
      />
      <StrategyDecisionCard
        section={strategySection}
        segment={segment}
        status={data?.status}
        calendar={calendar}
        loading={overview.isLoading}
        error={overview.error}
      />
      <DecisionPipelineCard
        strategy={strategySection}
        macro={data?.macro}
        calendar={calendar}
        status={data?.status}
      />
      <PositionAmountBar amount={positionAmount} onChange={setPositionAmount} />
      <StrategyPairCard
        title="全天候策略"
        tags={
          <Tag color="blue" style={{ marginInlineEnd: 0 }}>
            实际执行
          </Tag>
        }
      >
        <StrategyPairCol>
          <HoldingsCard
            section={data?.official}
            preview={data?.strategy.mode === 'preview' ? data.strategy.preview : null}
            segment={segment}
            loading={overview.isLoading}
            error={overview.error}
            positionAmount={positionAmount}
          />
        </StrategyPairCol>
        <StrategyPairCol>
          <RebalanceCard
            section={data?.rebalance}
            strategy={strategySection}
            loading={overview.isLoading}
            error={overview.error}
            positionAmount={positionAmount}
          />
        </StrategyPairCol>
      </StrategyPairCard>
      <PureAttackSection
        section={data?.pure_attack}
        segment={context.data?.pure_attack?.segment}
        loading={overview.isLoading}
        error={overview.error}
        positionAmount={positionAmount}
      />
      <RankingsSection
        section={context.data?.rankings}
        segment={segment}
        calendar={calendar}
        held={held}
        loading={context.isLoading}
        error={context.error}
      />
    </Space>
  );
}
