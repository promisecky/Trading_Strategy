import { Alert, Card, Col, Row, Space, Tag, Typography } from 'antd';
import { MACRO_REGIMES, type MacroRegime } from '@pentad/features/macro/regime';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

const QUADRANTS: MacroRegime[] = ['normal', 'sentiment', 'recovery', 'danger'];

const CONDITIONS: Record<MacroRegime, string> = {
  normal: '沪深300 在 MA250 上方 · breadth60 ≥ 30%',
  sentiment: '沪深300 在 MA250 上方 · breadth60 < 30%',
  recovery: '沪深300 在 MA250 下方 · breadth60 ≥ 30%',
  danger: '沪深300 在 MA250 下方 · breadth60 < 30%',
};

const READING: Record<MacroRegime, string> = {
  normal: '趋势健康，赚钱效应广泛。市场处在正常的风险偏好区间。',
  sentiment: '指数由权重股支撑，但多数 ETF 已经跌破自己的季度均线；内部结构先走弱。',
  recovery: '指数仍在年线下方，但越来越多 ETF 回到 MA60 上方；内部先修复。',
  danger: '趋势走弱，且赚钱效应广泛不足；这是熊市判定的基础象限，不是所有 danger 日都立即防御。',
};

const ACTION: Record<MacroRegime, string> = {
  normal: '执行进攻策略。',
  sentiment: '按非熊市处理，进攻或持有；但广度没有确认，需要警惕风险扩散。',
  recovery: '按非熊市处理；防御状态要等到固定节点才退出。',
  danger: '先看短期是否极端恐慌出清：进入防御需 10 日均上涨 ETF 占比 > 35%；已在防御中则需 ≤ 30% 或危险解除才退出。',
};

const BREADTH_READING = [
  { key: '80', range: '> 80%', color: 'green', text: '广泛上涨，趋势参与度很高' },
  { key: '60', range: '60–80%', color: 'green', text: '多数 ETF 在 MA60 上方' },
  { key: '40', range: '40–60%', color: 'blue', text: '分化、轮动' },
  { key: '30', range: '30–40%', color: 'orange', text: '偏弱，但还没到防御阈值' },
  { key: 'below30', range: '< 30%', color: 'red', text: '广泛跌破季度均线' },
  { key: 'below10', range: '< 10%', color: 'volcano', text: '极端弱势' },
];

export default function MacroQuadrant() {
  return (
    <div>
      <ArticleTitle
        title="宏观四象限：为什么要看沪深300下穿年线和 breadth60"
        lead="市场状态不是一个简单的牛熊开关，而是“趋势 × 广度”的二维坐标。沪深300 年线看中期趋势，breadth60 看内部赚钱效应；两者合起来，才能解释为什么有时候指数还在涨、市场却已经变弱。"
      />

      <Section title="1. 为什么看沪深300年线">
        <Paragraph>
          沪深300 是 A 股大中盘的核心宽基，也是我们排名和防御策略共同使用的基准。年线（MA250）是过去
          250 个交易日收盘价的简单平均，代表市场的中期成本线。它有两个特点：慢、稳。
        </Paragraph>
        <Paragraph>
          <Text strong>慢</Text>，意味着它不会因为一两天的反弹或下跌就改变方向；
          <Text strong>稳</Text>，意味着它适合做风险开关，而不是做短线择时。当沪深300 收盘跌破年线，
          说明过去一年买入的平均成本开始亏钱，中期趋势由强转弱。
        </Paragraph>
        <Paragraph>
          这是一个<Text strong>确认信号</Text>，不是预测信号：它不会在下跌第一天报警，但能过滤掉大部分日内噪音。
          我们不用 20 日或 60 日均线做同样的判断，因为它们更敏感，也更容易被短期波动反复穿越；
          年线滞后，但它的任务不是抢反弹，而是确认中期趋势是否已经坏掉。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          为什么是沪深300，而不是上证指数？上证指数受金融、石油等权重影响较大，成分结构与大中盘机构定价不完全一致；
          沪深300 覆盖沪深两市大中盘，是我们 ETF 池、排名和防御共同的基准，口径更统一。
        </Paragraph>
      </Section>

      <Section title="2. 为什么看 breadth60">
        <Paragraph>
          breadth60 不是指数涨跌，而是市场内部有多少 ETF 还在自己的季度趋势上。它的定义是：
          在境内 A 股权益 ETF 池中，收盘价高于自身 MA60 的 ETF 占比。每只 ETF 等权计数，不按规模加权。
        </Paragraph>
        <Paragraph>
          为什么是 60 个交易日？它大约是一个季度：比 5 日、20 日更平滑，不容易被一两天的反弹骗；
          比 250 日更敏感，能更早看到市场内部恶化。它衡量的是“赚钱效应的普遍性”，
          不是“今天多少只 ETF 上涨”。
        </Paragraph>
        <Paragraph>
          为什么阈值是 30%？30% 表示绝大多数 ETF 已经跌破季度均线，属于广泛的内部弱势；
          50% 附近只是涨跌参半。30% 是策略参数（BREADTH_THRESHOLD），不是市场公认定律；
          修改它必须重新回测，不能凭感觉调。
        </Paragraph>
        <Row gutter={[16, 6]} style={{ marginBottom: 12 }}>
          {BREADTH_READING.map((item) => (
            <Col xs={24} sm={12} key={item.key}>
              <Space size={6} align="baseline">
                <Tag
                  color={item.color}
                  style={{ minWidth: 72, textAlign: 'center', marginInlineEnd: 0 }}
                >
                  {item.range}
                </Tag>
                <Text>{item.text}</Text>
              </Space>
            </Col>
          ))}
        </Row>
        <Alert
          type="info"
          showIcon
          message="breadth60 不是什么"
          description="它不是“今天多少股票上涨”，不是全 A 股宽度，也不是估值指标。低 breadth 可以持续很久，它是风险确认指标，不是超卖抄底信号。"
        />
      </Section>

      <Section title="3. 两者为什么能组成四象限">
        <Paragraph>
          这两个指标分别回答两个不同的问题：<Text strong>趋势有没有坏</Text>，以及
          <Text strong>赚钱效应是否普遍</Text>。只看指数，会出现“指数还在年线上方，但大多数 ETF
          已经跌破 MA60”的背离；只看广度，会出现“广度已经改善，但指数仍在年线下方”的早期修复。
          把两个维度放在一起，才能区分“指数强、内部弱”和“指数弱、内部改善”。
        </Paragraph>
        <Paragraph type="secondary">
          横向：breadth60 是否 ≥ 30%；纵向：沪深300 是否在 MA250 上方。
        </Paragraph>
        <Row gutter={[12, 12]}>
          {QUADRANTS.map((key) => {
            const meta = MACRO_REGIMES[key];
            return (
              <Col xs={24} md={12} key={key}>
                <Card
                  size="small"
                  style={{ height: '100%', background: meta.bg, borderColor: meta.color }}
                >
                  <Space direction="vertical" size={6} style={{ width: '100%' }}>
                    <Space wrap size={6}>
                      <Tag color={meta.color}>{meta.label}</Tag>
                      <Text type="secondary">{CONDITIONS[key]}</Text>
                    </Space>
                    <Paragraph style={{ margin: 0 }}>{READING[key]}</Paragraph>
                    <Text strong>{ACTION[key]}</Text>
                  </Space>
                </Card>
              </Col>
            );
          })}
        </Row>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          单一牛熊开关在阈值附近会反复翻转。四象限把“趋势”和“广度”分开，
          避免把每一次广度走弱都当成熊市，也避免把每一次指数反弹都当成牛市。
        </Paragraph>
      </Section>

      <Section title="4. 熊市定义与四象限的执行">
        <Card
          size="small"
          style={{
            marginBottom: 14,
            borderColor: 'var(--pentad-danger-border)',
            background: 'var(--pentad-danger-bg)',
          }}
        >
          <Space direction="vertical" size={8} style={{ width: '100%' }}>
            <Space wrap size={8}>
              <Tag color="red">熊市定义</Tag>
              <Text strong>危险象限 + 短期未极端恐慌出清</Text>
            </Space>
            <Row gutter={[12, 8]}>
              <Col xs={24} md={11}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  基础条件 · 危险象限
                </Text>
                <div>
                  沪深300 &lt; MA250 且 breadth60 &lt; 30%
                </div>
              </Col>
              <Col xs={24} md={13}>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  短期过滤 · 10 日均上涨 ETF 占比
                </Text>
                <div>
                  <Tag color="red">进入防御</Tag>占比 &gt; 35%
                </div>
                <div>
                  <Tag color="orange">已在防御</Tag>占比 &gt; 30% 继续防御；≤ 30% 或危险解除，才在固定节点退出
                </div>
              </Col>
            </Row>
            <Text strong>
              熊市 = danger 象限 且 10 日均上涨 ETF 占比 &gt; 35%（新进防御时）
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              10 日均上涨 ETF 占比常态约 50%；35% 是新开防御的恐慌出清线，30% 是防御中的退出线。
            </Text>
          </Space>
        </Card>
        <Paragraph>
          执行口径以<Text strong>危险</Text>象限作为熊市的基础：沪深300 在 MA250 下方，且 breadth60 低于
          30%，风险条件成立。在此基础上增加短期恐慌出清过滤与滞回：从进攻/现金进入防御时，要求
          10 日均上涨 ETF 占比高于 35%，避免在恐慌底部新开防御；已在防御中时，使用更严格的 30% 退出线，
          只有该占比降到 30% 及以下（更深恐慌）或危险解除，才允许在固定节点退出防御，
          避免 35% 边界附近来回切换。其余状态按非熊市处理。
        </Paragraph>
        <Paragraph>
          四象限是状态地图，不是每日交易信号。策略不会因为今天从“危险”变成“尝试复苏”就立刻清仓或满仓，
          调仓仍然按固定 5 个交易日节点推进；防御可以因危险即时进入，但退出要等到下一个固定节点，
          避免单日反弹造成来回切换。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          所以在执行口径里：危险象限且 10 日均上涨 ETF 占比 &gt; 35% 才会触发防御；已在防御中时，
          只有占比 ≤ 30% 或危险解除才退出。四象限的价值在于解释“为什么市场看起来矛盾”，而不是制造更多买卖点。
        </Paragraph>
      </Section>

      <Section title="5. 边界与常见误解">
        <Space direction="vertical" size={6}>
          <Text>· breadth60 是 ETF 宽度，不是全 A 股宽度；同一指数可能有多只重复 ETF。</Text>
          <Text>· 两个指标都有滞后性；它们用于确认风险，不用于预测拐点。</Text>
          <Text>· 30% 是策略参数，不是自然规律；改阈值必须重新回测。</Text>
          <Text>· 低 breadth 可以持续很久；它不是“跌多了就该买”的信号。</Text>
          <Text>· 10 日均上涨 ETF 占比的常态约 50%；35% 是新开防御的恐慌出清线，30% 是防御退出线，都不是“上涨较多”。</Text>
          <Text>· 防御触发后仍可能亏损；年线下方也可能出现快速反弹，防御会踏空一部分。</Text>
        </Space>
      </Section>
    </div>
  );
}
