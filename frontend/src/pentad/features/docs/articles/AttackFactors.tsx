import { Alert, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import AttackFactorGallery from '../components/AttackFactorGallery';
import {
  ATTACK_FACTORS,
  type AttackFactorKey,
  type AttackFactorMeta,
  weightText,
} from '../data/attackFactors';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

type FactorRow = {
  key: AttackFactorKey;
  meta: AttackFactorMeta;
};

const FACTOR_ROWS: FactorRow[] = ATTACK_FACTORS.map((meta) => ({ key: meta.key, meta }));

const columns: ColumnsType<FactorRow> = [
  {
    title: '因子',
    width: 150,
    render: (_, row) => (
      <Space direction="vertical" size={0}>
        <Text strong>{row.meta.label}</Text>
        <Text type="secondary" style={{ fontSize: 11 }}>
          {row.meta.codeName}
        </Text>
      </Space>
    ),
  },
  {
    title: '权重',
    width: 70,
    align: 'right',
    render: (_, row) => (
      <Tag color={row.meta.weight > 0 ? 'blue' : 'orange'} style={{ marginInlineEnd: 0 }}>
        {weightText(row.meta.weight)}
      </Tag>
    ),
  },
  {
    title: '实际方向',
    width: 230,
    render: (_, row) => <Text>{row.meta.actualDirection}</Text>,
  },
  {
    title: '公式 / 窗口',
    width: 260,
    render: (_, row) => (
      <Space direction="vertical" size={0}>
        <Text>{row.meta.formula}</Text>
        <Text type="secondary" style={{ fontSize: 11 }}>
          {row.meta.window}
        </Text>
      </Space>
    ),
  },
  {
    title: '作用',
    width: 150,
    render: (_, row) => <Text type="secondary">{row.meta.role}</Text>,
  },
];

export default function AttackFactors() {
  return (
    <div>
      <ArticleTitle
        title="进攻策略因子：长期强、短期强、不过热"
        lead="进攻策略不是买跌得最多的，而是在强势趋势里买回撤浅、短期强、交易不过热的 ETF；6 个因子在同一时点给全市场排序，另有两项条件扣分（高位高波、行业拆分）。"
      />

      <Alert
        style={{ marginTop: 16 }}
        type="warning"
        showIcon
        message="先看名字陷阱：dd60 与 z20 的名字和实际方向相反"
        description="dd60 叫“60日回撤”，但权重为正，实际奖励“回撤浅、贴近 60 日高点”；z20 叫“20日超跌”，实际奖励“20 日风险调整后收益高、短期强”。这套策略是顺势，不是抄底；下面的说明以代码实际方向为准。"
      />

      <Section title="1. 先过滤，再评分">
        <Space direction="vertical" size={6} style={{ marginBottom: 12 }}>
          <Text>· 候选池：指数型-股票 ETF，且属于 A 股权益；排除 QDII、港股、海外、商品、债券。</Text>
          <Text>· 至少 62 根 K 线，有份额数据，最新规模 ≥ 2 亿元。</Text>
          <Text>· 最新成交额不低于当日候选池中位数；这是相对流动性门槛，避免把没有成交的标的排进前五。</Text>
          <Text>· 份额严格 T-1：排名和目标只使用信号日之前最后一个份额日期，避免未来函数。</Text>
          <Text>· 单个因子的有效样本少于 20 只时，该因子全员记中性 0；候选池整体不足 20 只时，没有有效排序。</Text>
        </Space>
        <Paragraph>
          每个因子先转成<Text strong>当日截面排名分 rank_z</Text>：把全市场候选按该因子从低到高排序，
          映射到大约 −1 到 +1。rank_z 不是 0–100 的百分位，也不是标准差 z；缺失值记 0，不参与排序。
          分数是<Text strong>相对排序</Text>，只在当天截面内有意义，不能跨日直接比较。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          价格因子用前复权收盘；份额先做折算甄别，再按 T-1 取数；成交额用成交量 × 未复权价近似。
        </Paragraph>
      </Section>

      <Section title="2. 六个因子总览">
        <Table<FactorRow>
          size="small"
          rowKey="key"
          columns={columns}
          dataSource={FACTOR_ROWS}
          pagination={false}
          scroll={{ x: 860 }}
        />
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          六个权重之和约为 0.35，不是 1；绝对数值不重要，排序只看相对大小。权重为正是“越高越加分”，
          权重为负是“越高越扣分”，所以表中“实际方向”比因子名字更值得看。
        </Paragraph>
      </Section>

      <Section title="3. 六因子图例：先看真实 ETF，再看典型形态">
        <Paragraph type="secondary">
          先在下方选择一只真实 ETF，再切换因子，看看这个因子在真实图上到底看什么；
          下面的有利/不利图是模拟路径，用来对照典型形态。价格因子用 K 线，份额用折线，
          成交额用柱状图，MACD 用 DIF/DEA 与量柱。
        </Paragraph>
        <AttackFactorGallery />
      </Section>

      <Section title="4. 因子之间怎么配合">
        <Space direction="vertical" size={8}>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>dd60、z20、r250 都是顺势/强度因子。</Text>
            三者同时高，说明这只 ETF 同时具备中期位置、短期强度和长期趋势，分数会集中；
            代价是风格反转时回撤也会集中。dd60 与 r250 不完全等价：一个看离 60 日高点多远，
            一个看过去一年涨了多少；一个是相对位置，一个是绝对收益。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>flow_z_60、amount_z_60 是反向的拥挤/情绪因子。</Text>
            份额短期流入越多、成交额放得越大，说明交易越拥挤、情绪越热，后续收益反而可能更弱。
            两者同高时扣分叠加；它们也可能和价格因子矛盾——价格强但资金流入、放量，
            说明趋势强但交易拥挤，最终分数取决于哪一边更极端。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>zero_cross_age 是趋势稳定性确认。</Text>
            它不区分金叉还是死叉，只看 DIF/DEA 多久没有变号；要结合 DIF 在零轴上方还是下方、
            以及 r250 的方向一起看。长期没穿也可能是单边下跌，年龄大不等于趋势好。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>高位高波扣分是尾部保险。</Text>
            它不是第七个因子，只在 20 日年化波动 ≥ 45% 且收盘价距 250 日高点不超过 3% 时，
            总分再减 0.10；只减不加，用来避免在极端高位追逐高波资产。
          </Paragraph>
        </Space>
      </Section>

      <Section title="5. 评分怎么变成持仓">
        <Space direction="vertical" size={6}>
          <Text>· 按总分从高到低排序，取前 5 只，等权持有。</Text>
          <Text>
            · 缓冲带：已持有的标的只要仍在第 15 名以内，就继续持有；空位再按同一份排名补足。
            这样不会因为从第 4 名滑到第 6 名就立刻卖出。
          </Text>
          <Text>· 调仓：S6.4.0 每 6 个交易日轮动（序号余 4，首个节点 2015-01-09）；偶数日允许首次建仓与防御转攻，节点之间持仓不变。</Text>
          <Text>· 时点：节点日收盘同时完成卖出和买入；排名使用 T-1 份额，不使用当天尚未发布的份额。</Text>
          <Text>· 分数是相对排序，不是预测收益；前 5 名也可能亏钱。</Text>
        </Space>
      </Section>

      <Section title="6. 附加扣分：高位高波与行业拆分">
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            message="高位高波：尾部风险保险"
            description="当 20 日年化波动 ≥ 45%，且收盘价距 250 日高点不超过 3% 时，总分再减 0.10。它只减不加，用来避免在极端高位追逐高波资产；条件不满足时不扣分。"
          />
          <Alert
            type="info"
            showIcon
            message="拆分风险降权（v12）：多行业暴露 + 小宽基联动"
            description="行业主题 ETF 在板块前期大涨（近 60 日涨超 20%，或接近 250 日高点且 60 日为正）后出现份额拆分（份额放大 ratio > 1）时，从拆分次日 T+1 起 40 个交易日内（约两个月），对活跃行业暴露达到 30% 的行业主题 ETF 总分固定再减 0.20（多行业按最大暴露只扣一次）。科创板、创业板、双创等板块型宽基（科创50/100/200/综指、创业板/创业板50/创业大盘、双创50/科创创业等）若命中关联行业，则总分固定再减 0.20；沪深300/中证500/中证1000/A500 等大宽基不参与联动。同一基金公司 20 个交易日内跨行业批量拆分、熊市拆分、未分类/其他行业不触发；行业优先且行业与宽基不叠加。只降低行业/板块间相对排序，不改变同行业内部排序。全天候执行层：若有效拆分 T+1 命中当前进攻持仓，当日收盘立即按降权后排名 clean 掉命中标的并补足目标，不等固定 5 日节点。原始行情、份额数据与主题份额增长因子不因此改动。"
          />
        </Space>
      </Section>

      <Section title="7. 常见误解与边界">
        <Space direction="vertical" size={6}>
          <Text>· 名字里的“回撤/超跌”不是抄底：代码奖励的是回撤浅、短期强。</Text>
          <Text>· rank_z 是 −1 到 +1 的截面分位，不是 0–100 的百分位；缺失记 0。</Text>
          <Text>· 分数只在当天截面内有意义，不能跨日直接比较。</Text>
          <Text>· 横截面排序不是择时信号；如果全市场一起下跌，前 5 名也可能亏钱。</Text>
          <Text>· 因子权重和方向来自研究，调整必须重新回测；不要凭近期表现随意改。</Text>
          <Text>· 2015–2017 年候选池样本偏少，排序区分度不足；正式评估应更看重 2018 年之后。</Text>
          <Text>· 策略只使用信号日及之前的价格、成交额和 T-1 份额，不引用未来数据。</Text>
          <Text>· 这是研究与复盘工具，不构成投资建议，也不自动交易。</Text>
        </Space>
      </Section>
    </div>
  );
}
