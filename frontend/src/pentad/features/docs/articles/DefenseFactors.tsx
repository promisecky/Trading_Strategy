import { Alert, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

type FloorRow = { key: string; condition: string; requirement: string };

const FLOORS: FloorRow[] = [
  {
    key: 'history',
    condition: '历史长度',
    requirement: '60 日窗口至少 50 个有效收益，且至少 8 个沪深300 下跌日',
  },
  { key: 'capture', condition: '下跌捕获', requirement: '< 1：下跌日平均跌幅小于沪深300' },
  { key: 'beta', condition: 'Beta', requirement: '< 1：对沪深300 的敏感度低于宽基' },
  {
    key: 'liquidity',
    condition: '流动性',
    requirement: '20 日成交额中位数 ≥ max(50 万元, 候选池中位数)',
  },
  {
    key: 'ma60',
    condition: 'MA60',
    requirement: '决策日收盘 ≥ 自身 MA60；水下标的在选 top3 时跳过',
  },
  {
    key: 'exclude',
    condition: '品种排除',
    requirement: '排除 QDII、港股、海外、商品、黄金、债券',
  },
];

type FactorRow = {
  key: string;
  factor: string;
  weight: string;
  direction: string;
  meaning: string;
  why: string;
};

const FACTORS: FactorRow[] = [
  {
    key: 'down_capture',
    factor: '下跌捕获',
    weight: '1/5',
    direction: '越低越好',
    meaning: '沪深300 下跌日，ETF 平均跌幅 / 沪深300 平均跌幅',
    why: '防御的第一性原理：跌得比宽基少',
  },
  {
    key: 'down_excess',
    factor: '下跌超额',
    weight: '1/5',
    direction: '越高越好',
    meaning: '下跌日 ETF 收益 - 沪深300 收益的平均值',
    why: '奖励在下跌日仍有相对收益的标的',
  },
  {
    key: 'beta',
    factor: 'Beta',
    weight: '1/5',
    direction: '越低越好',
    meaning: '对沪深300 的敏感度',
    why: '降低系统性风险暴露',
  },
  {
    key: 'vol',
    factor: '60 日波动',
    weight: '1/5',
    direction: '越低越好',
    meaning: '年化 60 日波动率',
    why: '低波动带来更稳定的净值',
  },
  {
    key: 'dd120',
    factor: '120 日回撤',
    weight: '1/5',
    direction: '越接近 0 越好',
    meaning: '当前价距 120 日高点的回撤',
    why: '避免已经深度下跌、趋势仍在恶化的标的',
  },
];

const floorColumns: ColumnsType<FloorRow> = [
  { title: '条件', dataIndex: 'condition', width: 110 },
  { title: '要求', dataIndex: 'requirement' },
];

const factorColumns: ColumnsType<FactorRow> = [
  { title: '因子', dataIndex: 'factor', width: 110 },
  { title: '权重', dataIndex: 'weight', width: 64 },
  { title: '方向', dataIndex: 'direction', width: 110 },
  { title: '含义', dataIndex: 'meaning', width: 230 },
  { title: '为什么', dataIndex: 'why' },
];

export default function DefenseFactors() {
  return (
    <div>
      <ArticleTitle
        title="防御策略因子：先少跌，再分散"
        lead="防御策略不是买“名字像防御”的 ETF，而是先用硬底线筛掉跌得比宽基多、比宽基更敏感、流动性不足的标的，再用 5 个因子选出抗跌形态最强、彼此不完全重复的 3 只。"
      />

      <Section title="1. 什么时候启用">
        <Paragraph>
          防御在<Text strong>熊市</Text>启用：breadth60 低于 30%，且沪深300 在 MA250 下方；
          从进攻转入防御要求 10 日均上涨 ETF 占比高于 35%，避免在极端恐慌出清时新开防御；
          已在防御中时，需要该占比降到 30% 及以下或危险解除，才在下一个固定节点退出。
          熊市触发可以即时进入防御，避免单日反弹造成来回切换。
        </Paragraph>
        <Paragraph>
          防御不是空仓。组合保留 40% 的动态权益，另外 60% 配置国债 511010，用国债做风险缓冲。
          这部分权益仍然可能下跌，防御的目标是降低回撤和波动，不是保证正收益。
        </Paragraph>
      </Section>

      <Section title="2. 硬底线：先淘汰，再评分">
        <Table<FloorRow>
          size="small"
          rowKey="key"
          columns={floorColumns}
          dataSource={FLOORS}
          pagination={false}
          scroll={{ x: 620 }}
        />
        <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>
          宽基不按名字排除：只要通过硬底线，宽基也可以入选。国债 511010 不进入权益候选池，
          只在组合里固定提供缓冲。所以“防御 ETF”不等于“红利/低波 ETF”，最终由数据决定。
        </Paragraph>
      </Section>

      <Section title="3. 五个防御因子">
        <Table<FactorRow>
          size="small"
          rowKey="key"
          columns={factorColumns}
          dataSource={FACTORS}
          pagination={false}
          scroll={{ x: 760 }}
        />
        <Space direction="vertical" size={8} style={{ marginTop: 12 }}>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>下跌捕获</Text> 是防御的第一性原理：沪深300 下跌日，ETF 平均跌幅除以沪深300
            平均跌幅。小于 1 表示跌得比宽基少；越小越好。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>下跌超额</Text> 看的是绝对差值，而不是比值：下跌日 ETF 收益减去沪深300 收益，
            再取平均。它和下跌捕获互补，避免“宽基跌得很少时，比值看起来很好”的误判。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>Beta + 60 日波动</Text> 控制系统性敏感度和净值波动。Beta 低不等于波动低，
            两者一起看，才能避免选到“对指数不敏感、但自身波动很大”的资产。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>120 日回撤</Text> 避免“落刀”：一只已经深度下跌、趋势仍在恶化的 ETF，
            即使短期跌得少，也不一定是好的防御资产。回撤越接近 0 越好。
          </Paragraph>
          <Paragraph type="secondary" style={{ margin: 0 }}>
            五项等权，先把每项转成候选池内的截面排名分，再取平均。没有哪一项可以单独决定结果；
            单看低 Beta 或低波动，很容易选出“不像权益”的资产，所以必须先过硬底线。
          </Paragraph>
        </Space>
      </Section>

      <Section title="4. 从分数到组合">
        <Space direction="vertical" size={6}>
          <Text>· 按防御分从高到低遍历候选。</Text>
          <Text>· 跳过 MA60 水下的标的；评分仍用全池，不改变其他标的的分数。</Text>
          <Text>· 与已选标的的 120 日最大正相关 &gt; 0.80 就跳过；最多选 3 只。</Text>
          <Text>· 权益总仓位 40%，按 1/60 日波动分配；单只权益不超过组合的 20%（权益仓位的 50%）。</Text>
          <Text>· 剩余 60% 买入国债 511010。</Text>
        </Space>
        <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>
          所以最终 top3 不一定是防御分前三名。相关性是分散约束，不是收益预测；
          目的是选三只“抗跌逻辑不完全重复”的标的，而不是三只分数最高的同风格资产。
          40/60 是回测后的回撤优先折中，不是理论最优。
        </Paragraph>
      </Section>

      <Section title="5. 边界">
        <Alert
          type="warning"
          showIcon
          message="防御不是保本承诺"
          description="防御期仍有 40% 权益，权益会跌；国债也会有小幅波动。危险触发有滞后，防御可能错过快速反弹；相关性上限也不能保证危机中真正分散。"
        />
        <Space direction="vertical" size={6} style={{ marginTop: 12 }}>
          <Text>· 防御触发由收盘宏观事实确认，不使用盘中情绪；盘中只能做只读预估。</Text>
          <Text>· 防御排名只使用决策日及之前的数据；不使用未来数据。</Text>
          <Text>· 流动性是历史成交额口径，极端行情下可能迅速消失。</Text>
          <Text>· 这是研究与复盘工具，不构成投资建议，也不自动交易。</Text>
        </Space>
      </Section>
    </div>
  );
}
