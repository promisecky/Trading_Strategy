import { Alert, Card, Col, Row, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

type CompareRow = {
  key: string;
  item: string;
  attack: string;
  defense: string;
};

const COMPARE: CompareRow[] = [
  { key: 'goal', item: '投资目标', attack: '捕捉超额收益', defense: '尽全力保护本金' },
  { key: 'when', item: '使用时机', attack: '非熊市（含危险象限恐慌出清）', defense: '熊市（危险象限且未极端恐慌出清）' },
  { key: 'universe', item: '候选池', attack: '全市场 A 股权益 ETF', defense: '通过硬底线的抗跌候选' },
  { key: 'select', item: '选股', attack: '6 因子排序，取前 5', defense: '5 因子排序，取前 3 + 相关性去重' },
  { key: 'weight', item: '权重', attack: '等权 × 沪深300波动率暴露（20%—100%）', defense: '40% 权益逆波动 + 60% 国债' },
  {
    key: 'rebalance',
    item: '调仓',
    attack: '每 6 个交易日轮动；偶数日允许建仓/转攻',
    defense: '每 6 个交易日再平衡；偶数日允许退出防御，危险触发可即时进入',
  },
  { key: 'risk', item: '风险特征', attack: '弹性大、回撤也更大', defense: '波动低、回撤优先，但可能踏空反弹' },
];

const compareColumns: ColumnsType<CompareRow> = [
  { title: '维度', dataIndex: 'item', width: 110 },
  { title: '进攻策略', dataIndex: 'attack' },
  { title: '防御策略', dataIndex: 'defense' },
];

export default function StrategyOverview() {
  return (
    <div>
      <ArticleTitle
        title="两套策略：进攻与防御"
        lead="两套策略不是两个同时运行的产品，而是一套全天候策略的两个风险档位：非熊市用进攻，熊市用防御。一个负责赚超额，一个负责守本金。"
      />

      <Section title="1. 进攻策略：在非熊市里赚超额">
        <Paragraph>
          进攻策略的目标是<Text strong>捕捉市场强势板块轮动</Text>。它假设市场不是齐涨齐跌，
          而是总有相对更强的方向；策略要做的，是在这些方向里找到“长期趋势仍然强、短期又出现回调”的 ETF，
          而不是每天追当天涨得最多的。
        </Paragraph>
        <Paragraph>
          它用 6 个因子给全市场 A 股权益 ETF 做横截面排序，取前 5 只等权持有，S6.4.0 每 6 个交易日轮动（序号余 4），偶数日允许首次建仓/转攻；
          已持有的标的只要还在前 15 名，就继续留在缓冲带，减少不必要的换手。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          它不是指数预测工具，也不保证每年都跑赢。它的代价是波动和回撤更大；
          在全面下跌或风格突然切换时，进攻组合也会受伤。
        </Paragraph>
      </Section>

      <Section title="2. 防御策略：在熊市里守本金">
        <Paragraph>
          防御策略的目标是<Text strong>尽全力保护本金</Text>。它先要求候选“跌得比宽基少、对宽基不更敏感、
          流动性足够”，再在通过底线的候选里选出抗跌形态最强的 3 只，并控制彼此的相关性。
        </Paragraph>
        <Paragraph>
          它不是空仓：防御期仍然保留 40% 的动态权益，另外 60% 配置国债，用国债做风险缓冲。
          权益部分按逆波动率分配，波动越低的标的权重越高；单只权益不超过组合的 20%。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          防御也不是“不会亏”。它只是把组合从高波资产转向更抗跌的权益和国债，
          目标是降低回撤和波动，不是保证正收益；市场快速反弹时，防御也会踏空一部分。
        </Paragraph>
      </Section>

      <Section title="3. 两套策略怎么衔接">
        <Paragraph>
          两套策略由同一个全天候状态机调度：宏观危险象限且短期未极端恐慌出清时进入防御（已在防御中则需更深恐慌或危险解除才在固定节点退出），其余状态执行进攻或在途持有。
          它们共用同一条 5 个交易日固定节点，防御可以因危险即时进入，但退出要等到下一个固定节点，
          避免单日反弹造成来回切换。
        </Paragraph>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={12}>
            <Card size="small" style={{ height: '100%', borderTop: '3px solid var(--pentad-up)' }}>
              <Space direction="vertical" size={6}>
                <Tag color="red">牛市 / 非危险</Tag>
                <Text strong>进攻策略</Text>
                <Text type="secondary">投资目标：捕捉超额收益</Text>
              </Space>
            </Card>
          </Col>
          <Col xs={24} md={12}>
            <Card size="small" style={{ height: '100%', borderTop: '3px solid var(--pentad-orange)' }}>
              <Space direction="vertical" size={6}>
                <Tag color="orange">熊市 / 危险</Tag>
                <Text strong>防御策略</Text>
                <Text type="secondary">投资目标：尽全力保护本金</Text>
              </Space>
            </Card>
          </Col>
        </Row>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          为什么不是同时运行两套？因为资金只有一份，同时持有进攻和防御会稀释“现在到底该承担多少风险”这个判断。
          两套策略是分工，不是两个产品。
        </Paragraph>
      </Section>

      <Section title="4. 一张表对比">
        <Table<CompareRow>
          size="small"
          rowKey="key"
          columns={compareColumns}
          dataSource={COMPARE}
          pagination={false}
          scroll={{ x: 640 }}
        />
      </Section>

      <Section title="5. 边界">
        <Alert
          type="warning"
          showIcon
          message="研究与复盘工具，不是投资建议"
          description="两套策略都不自动交易，也不保证收益。历史回测和样本外结果只是研究证据；市场状态确认有滞后，防御可能踏空反弹，进攻可能遭遇突然转熊。"
        />
        <Space direction="vertical" size={6} style={{ marginTop: 12 }}>
          <Text>· 两套策略的切换依据是收盘确认的宏观事实，不是盘中情绪。</Text>
          <Text>· 调仓按固定 5 个交易日节点推进；不会因为单日象限变化频繁交易。</Text>
          <Text>· 任何因子、阈值或权重调整，都必须重新回测和验收，不能直接上线。</Text>
        </Space>
      </Section>
    </div>
  );
}
