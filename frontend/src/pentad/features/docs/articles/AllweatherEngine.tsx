import { Alert, Card, Col, Row, Space, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import { DOCS_PATH } from '@pentad/app/routes';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

const CAPABILITIES = [
  {
    key: 'regime',
    title: '判环境',
    why: '先判断今天处在什么市场状态，而不是每天猜涨跌。',
    tag: '宏观',
    color: 'blue',
  },
  {
    key: 'switch',
    title: '切攻防',
    why: '一套固定状态机决定什么时候进攻、什么时候防御，减少情绪化切换。',
    tag: '状态机',
    color: 'purple',
  },
  {
    key: 'attack',
    title: '选进攻',
    why: '在 A 股权益 ETF 里找相对强势方向，并用缓冲带降低无谓换手。',
    tag: '选基',
    color: 'red',
  },
  {
    key: 'overlay',
    title: '调暴露',
    why: '市场波动放大时逐步降低进攻仓位，高波动期不再满仓硬扛。',
    tag: '风控',
    color: 'orange',
  },
  {
    key: 'defense',
    title: '守本金',
    why: '熊市里先找抗跌资产，再用国债做缓冲，目标是控制回撤。',
    tag: '防御',
    color: 'gold',
  },
  {
    key: 'ledger',
    title: '稳执行',
    why: '固定节奏、收盘成交、逐日账本，让规则可执行、结果可复现。',
    tag: '执行',
    color: 'green',
  },
  {
    key: 'observe',
    title: '可复盘',
    why: '历史重建、盘中预估、收盘确认共用一套规则，每天发生了什么都能查。',
    tag: '可解释',
    color: 'cyan',
  },
];

const FACTOR_READING = [
  ['长期趋势', '过去一年相对强势的 ETF，更容易继续被资金选择。'],
  ['近期位置', '靠近阶段高点、回撤较浅的品种，上方套牢盘更少。'],
  ['短期强度', '过去 20 日风险调整后的强势程度，用来确认趋势仍在。'],
  ['趋势稳定', '较长时间内没有频繁反转的品种，比刚剧烈波动的更稳。'],
  ['份额拥挤', '短期申购过于拥挤时反而减分，避免追在情绪高点。'],
  ['短期放量', '近 5 日明显放量也偏谨慎，防止把情绪脉冲当成趋势。'],
];

export default function AllweatherEngine() {
  return (
    <div>
      <ArticleTitle
        title="全天候策略引擎：它具备哪些能力，为什么这样设计"
        lead="全天候不是一份排名，也不是每天凭感觉决定进攻还是防御。它把宏观判断、攻防切换、进攻选基、风险暴露、防御配置、执行账本和复盘串成一套可重复的流程。这里不展开代码实现，重点讲清楚：我们有哪些能力，以及每项能力为什么存在。"
      />

      <Section title="1. 先说总览：一套引擎，七项核心能力">
        <Row gutter={[12, 12]}>
          {CAPABILITIES.map((item) => (
            <Col xs={24} sm={12} lg={8} key={item.key}>
              <Card size="small" style={{ height: '100%' }}>
                <Space direction="vertical" size={6} style={{ width: '100%' }}>
                  <Space wrap size={6}>
                    <Text strong>{item.title}</Text>
                    <Tag color={item.color}>{item.tag}</Tag>
                  </Space>
                  <Text type="secondary" style={{ fontSize: 13 }}>
                    {item.why}
                  </Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          这些能力不是互相独立的指标堆叠：先判断环境，再决定攻防；进攻时选基并控制暴露；
          防御时优先保本金；最后用一套账本把每天的结果记录下来。
        </Paragraph>
      </Section>

      <Section title="2. 能力一：判断市场环境，不靠感觉猜牛熊">
        <Paragraph>
          系统先回答一个更基础的问题：<Text strong>今天处在怎样的市场环境？</Text>
          它不预测明天涨还是跌，而是用两个已经确认的事实来定状态：
        </Paragraph>
        <Space direction="vertical" size={6}>
          <Text>· <Text strong>趋势</Text>：沪深300 在年线（MA250）上方还是下方；</Text>
          <Text>· <Text strong>广度</Text>：有多少比例的 A 股权益 ETF 站上自己的季度均线（MA60）；</Text>
          <Text>· <Text strong>危险象限</Text>：沪深300 在年线下方，同时 breadth60 低于 30%。</Text>
        </Space>
        <Paragraph style={{ marginTop: 10 }}>
          光看危险象限还不够：如果市场已经跌到极端恐慌，继续在底部新开防御，很容易刚卖掉就遇到反弹。
          所以系统再加一层短期恐慌过滤：
        </Paragraph>
        <Card
          size="small"
          style={{
            marginBottom: 12,
            background: 'var(--pentad-table-head)',
            borderColor: 'var(--pentad-border)',
          }}
        >
          <Space direction="vertical" size={5}>
            <Text>· 从进攻转入防御：10 日均上涨 ETF 占比 <Text strong>高于 35%</Text>，才进入熊市防御；</Text>
            <Text>· 已经在防御中：占比 <Text strong>高于 30%</Text> 继续防御；≤ 30% 或危险解除，才允许退出；</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              35% / 30% 是滞回带：既避免恐慌底部乱开防御，也避免阈值附近来回翻转。
            </Text>
          </Space>
        </Card>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          为什么要这样做？因为宏观判断的任务是<Text strong>确认状态</Text>，不是抢拐点。
          它慢一点，但能过滤掉大部分日内噪音，让后面的攻防切换有统一依据。
        </Paragraph>
      </Section>

      <Section title="3. 能力二：一套固定规则决定何时进攻、何时防御">
        <Paragraph>
          系统只有三种状态：<Tag color="red">进攻</Tag>、<Tag color="orange">防御</Tag>、<Tag>现金</Tag>（全天候仅历史首日用到）。
          决策是一条流水线：先分持仓，再把宏观翻译成熊/非熊（进攻 35%、防御 30% 两条滞回线），
          然后按顺序提问——熊当天逃、轮动日换票、拆分 T+1 插队、其余持有不动；防御熊市守网格、非熊等偶数日切攻。
          命中第一个“是”就干活，走到底就持有不动。
        </Paragraph>
        <Paragraph style={{ marginBottom: 0 }}>
          <Link to={`${DOCS_PATH}/decision-pipeline`}>
            → 打开子篇《决策流水线》：可直接照着执行的问题清单与代码对照表
          </Link>
        </Paragraph>
      </Section>

      <Section title="4. 能力三：进攻时选出相对最强的方向">
        <Paragraph>
          非熊市阶段，系统在全市场 A 股权益 ETF 里做横截面排序，选出排名前 5 只等权持有。
          它不猜哪个行业会突然爆发，而是看谁已经表现出持续强势。排序主要看六件事：
        </Paragraph>
        <Row gutter={[12, 12]}>
          {FACTOR_READING.map(([title, why]) => (
            <Col xs={24} md={12} key={title}>
              <Card size="small" style={{ height: '100%' }}>
                <Space direction="vertical" size={4}>
                  <Text strong>{title}</Text>
                  <Text type="secondary" style={{ fontSize: 13 }}>
                    {why}
                  </Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
        <Paragraph style={{ marginTop: 12 }}>
          选出来之后，系统还有一条<Text strong>缓冲带</Text>：已经持有的 ETF，只要还排在前 15 名就继续留着，
          掉出前 15 才卖，空位再按排名补进来。这样做的原因是：强势方向经常会轮动，
          如果每次排名略有变化就全换一遍，换手和交易成本会吃掉收益。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          换句话说，进攻能力不是“每天追涨得最猛的”，而是“在中期趋势还在、短期没有过度拥挤的方向里，
          持有相对最强的那一小组”。
        </Paragraph>
      </Section>

      <Section title="5. 能力四：给进攻仓位装一个渐进式“波动率刹车”">
        <Paragraph>
          即使选对了强势方向，如果市场整体进入高波动阶段，满仓进攻也会承受很大的回撤。
          所以系统在进攻组合上再加一层固定的减仓规则：<Text strong>用沪深300的 20 日已实现波动率，调节进攻仓位占总组合的比例</Text>。
        </Paragraph>
        <Card
          size="small"
          style={{
            marginBottom: 12,
            background: 'var(--pentad-table-head)',
            borderColor: 'var(--pentad-border)',
          }}
        >
          <Space direction="vertical" size={5}>
            <Text>· 波动率 ≤ 20%：进攻暴露 100%；</Text>
            <Text>· 波动率在 20%—35% 之间：线性降到 20%；</Text>
            <Text>· 波动率 ≥ 35%：保留 <Text strong>20% 进攻底仓</Text>，不全部清空；</Text>
            <Text>· 每天最多减仓 20 个百分点，最多恢复 10 个百分点；</Text>
            <Text>· 今天用昨天收盘后的波动率，不使用未来数据。</Text>
          </Space>
        </Card>
        <Paragraph>
          为什么是“渐进减仓”，不是直接空仓？因为波动率升高往往意味着风险在聚集，但并不是每次都立刻崩盘；
          渐进减仓既能降低高波动期的回撤，又保留了底仓参与后续修复的可能。反过来，恢复速度比减仓慢，
          是为了避免一两天反弹就重新满仓追进去。
        </Paragraph>
        <Paragraph>
          它只调整<Text strong>进攻权益的比例</Text>，不改变选出来的 ETF，也不动防御状态。
          风险信号每天计算，但<Text strong>实际只在轮动节点、偶数允许日或拆分插队时执行</Text>；其余日子不因为 overlay 交易，持仓按原权重自然漂移，不会打乱 6 日节奏。
        </Paragraph>
        <Paragraph>
          v5 还增加了一层“资金潮结构刹车”：观察境内行业/主题 ETF 的 20 日规模加权份额增长，
          当它处于过去 250 个交易日分位的前 20% 时，按分位把进攻目标再降到最低 <Text strong>50%</Text>，
          并与波动率暴露路径相乘；历史不足时默认不调整。它不预测明天涨跌，而是在资金集中申购、
          结构性过热时主动收缩进攻敞口。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          例子：2024-10-14 是 S6.4.0 的轮动节点，当时波动率信号已经升到高位，系统在当天收盘把下一交易日的进攻暴露路径降到 20% 底仓，剩余 80% 留作现金。
          9 月底到 10 月 8 日之间信号路径虽然在变化，但非节点日并不逐日交易。它不是预测暴跌，而是在高波动阶段主动少承担一点风险。
        </Paragraph>
      </Section>

      <Section title="6. 能力五：防御时先保本金，再谈收益">
        <Paragraph>
          熊市阶段，系统不是简单空仓，而是切换到更抗跌的资产组合：
        </Paragraph>
        <Space direction="vertical" size={6}>
          <Text>· 先过硬底线：只选 A 股权益 ETF，规模和流动性要达标；</Text>
          <Text>· 再看抗跌能力：下跌时比宽基跌得少、对宽基不更敏感、波动和回撤更低；</Text>
          <Text>· 选 top3，并检查彼此相关性，避免三只其实押注同一个风险；</Text>
          <Text>· 最终配置：<Text strong>40% 动态防御权益 + 60% 国债</Text>；</Text>
          <Text>· 如果防御候选缺失，自动退化为 100% 国债，保证规则可执行。</Text>
        </Space>
        <Paragraph style={{ marginTop: 10 }}>
          为什么防御也要留权益，而不是全买国债？因为防御的目标是在熊市里降低组合波动和回撤，
          而不是彻底放弃市场；用国债做主要缓冲，再用一小组抗跌权益保留一定弹性。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          防御不是不会亏，也不保证跑赢反弹；它的代价是市场快速转强时会踏空一部分。
          这是用“少亏”换取“能留在场上”的取舍。
        </Paragraph>
      </Section>

      <Section title="7. 能力六：执行有节奏，结果可复现">
        <Paragraph>
          一套策略能不能长期执行，关键不只是“想得对”，还要“每天都按同一套账本算清楚”。
          系统在这一点上做了几件事：
        </Paragraph>
        <Space direction="vertical" size={6}>
          <Text>· 每天先按收盘价盯市，算出当日收益、每只 ETF 的贡献和权重漂移；</Text>
          <Text>· 在收盘按目标权重执行，先卖后买；新增买入必须有当日真实价格；</Text>
          <Text>· 6 日轮动节点决定定期换仓、偶数日决定跨状态切换，临时攻防切换与拆分插队不移动后续节点；</Text>
          <Text>· 每日保存状态、持仓、盈亏和成交，重建和断点续跑结果一致；</Text>
          <Text>· 规则版本随结果一起记录，改规则就必须重新计算，不能偷偷混用。</Text>
        </Space>
        <Paragraph style={{ marginTop: 10 }}>
          这样做的原因是：策略最容易坏的环节往往不是判断，而是执行漂移。
          固定节奏、统一账本和规则版本，能让每天的组合状态都可追溯、可复算。
        </Paragraph>
      </Section>

      <Section title="8. 能力七：历史、盘中、收盘，三种视角一套规则">
        <Row gutter={[12, 12]}>
          <Col xs={24} md={8}>
            <Card size="small" style={{ height: '100%' }}>
              <Space direction="vertical" size={5}>
                <Tag color="blue">历史重建</Tag>
                <Text>用历史数据和上一日断点逐日重算，补齐完整日度账本。</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>为什么：让长期记录和回测可复现。</Text>
              </Space>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card size="small" style={{ height: '100%' }}>
              <Space direction="vertical" size={5}>
                <Tag color="gold">盘中预估</Tag>
                <Text>用最近正式持仓、当前可用宏观和排名，模拟“如果现在收盘会怎样”。</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>为什么：盘中能提前知道规则会怎么动作，但不落库。</Text>
              </Space>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card size="small" style={{ height: '100%' }}>
              <Space direction="vertical" size={5}>
                <Tag color="green">收盘确认</Tag>
                <Text>等当日数据全部确认后，按同一套规则生成正式记录。</Text>
                <Text type="secondary" style={{ fontSize: 12 }}>为什么：保证正式记录可信，不被盘中数据污染。</Text>
              </Space>
            </Card>
          </Col>
        </Row>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          三种模式共用同一套判断规则，区别只在输入来源和是否写入账本。
          盘中预估不会修改正式持仓，也不能作为下一日的起点。
        </Paragraph>
      </Section>

      <Section title="9. 能力八：让你看得见引擎在做什么">
        <Paragraph>
          策略不是黑盒。系统在记录页、今日页和全天候日度里展示：
        </Paragraph>
        <Space direction="vertical" size={6}>
          <Text>· 当天市场状态、宏观输入和切换原因；</Text>
          <Text>· 当前进攻暴露路径信号、沪深300波动率、行业/主题份额结构乘数，以及实际持仓和现金比例；</Text>
          <Text>· 收盘持仓、每只 ETF 的权重、涨跌和贡献；</Text>
          <Text>· 当日成交记录，包括因为风控调整仓位产生的交易；</Text>
          <Text>· 本段收益、上段收益、回撤和净值走势。</Text>
        </Space>
        <Paragraph style={{ marginTop: 10 }}>
          这样做的原因是：只有看得见“为什么现在这个仓位”，才谈得上信任和执行；
          如果只看到一个净值曲线，很容易在回撤时怀疑规则，或者在上涨时随意加码。
        </Paragraph>
      </Section>

      <Section title="10. 能力边界：它不做什么">
        <Alert
          type="warning"
          showIcon
          message="这是一个规则化的复盘与执行框架，不是收益保证"
          description="它不预测牛熊会持续多久，不保证每段都赚钱，也不能替代自己的风险判断。"
        />
        <Space direction="vertical" size={6} style={{ marginTop: 12 }}>
          <Text>· 它不能预测明天涨跌，只根据已经确认的数据调整状态和仓位；</Text>
          <Text>· 防御可能亏钱、也可能踏空反弹；进攻可能遇到突然转熊；</Text>
          <Text>· 波动率刹车是降低风险暴露，不是提高收益的发动机；强牛市里它会少赚一部分；</Text>
          <Text>· 突发跳空或单日暴跌可能快于信号，第一波损失无法完全避免；</Text>
          <Text>· 任何参数、规则或权重调整，都要重新回测、升级规则版本并全量重建。</Text>
        </Space>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          一句话总结：全天候引擎的能力不是“猜得准”，而是<Text strong>把判断、选择、风控、执行和复盘放进同一套可重复的规则里</Text>，
          让你知道今天为什么这样做，以及明天发生什么时规则会怎么应对。
        </Paragraph>
      </Section>
    </div>
  );
}
