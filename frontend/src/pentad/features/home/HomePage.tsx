import { Alert, Button, Card, Col, Divider, Row, Space, Tag, Typography } from 'antd';
import { Link } from 'react-router-dom';
import {
  CALENDAR_PATH,
  DOCS_PATH,
  OPS_PATH,
  RECORDS_PATH,
  FOLLOW_PATH,
  TODAY_PATH,
  dataLibraryPath,
} from '@pentad/app/routes';

const { Title, Paragraph, Text } = Typography;

const MACRO_INPUTS = [
  {
    key: 'trend',
    label: '趋势',
    title: '沪深300 vs MA250',
    body: '看中期趋势是否走弱：沪深300 收盘价是否在 MA250 下方。',
  },
  {
    key: 'breadth',
    label: '广度',
    title: 'breadth60 · 赚钱效应',
    body: '全市场 ETF 中，收盘价在 MA60 上方的比例；低于 30% 说明赚钱效应不足。',
  },
  {
    key: 'panic',
    label: '短期过滤',
    title: '10日均上涨 ETF 占比',
    body: '常态约 50%；高于 35% 才新开防御，已在防御中则 ≤ 30% 或危险解除才退出。',
  },
  {
    key: 'state',
    label: '状态',
    title: '牛市 / 熊市',
    body: '熊市 = danger 象限 + 10日均上涨 ETF 占比 > 35%；已在防御中按 30% 退出线执行。',
  },
];

const STRATEGIES = [
  {
    key: 'attack',
    tag: '进攻策略',
    tone: '牛市使用',
    color: 'red',
    accent: 'var(--pentad-up)',
    headline: '捕捉市场强势板块轮动',
    body: '在进攻排名中持有最强的一批 ETF；排名明显走弱才换仓，减少频繁交易。',
    goal: '投资目标 · 捕捉超额收益',
  },
  {
    key: 'defense',
    tag: '防御策略',
    tone: '熊市使用',
    color: 'orange',
    accent: 'var(--pentad-orange)',
    headline: '捕捉最强的抗跌形态',
    body: '先剔除跌得比宽基还多的标的，再在抗跌候选中分散配置；用国债做风险缓冲。',
    goal: '投资目标 · 尽全力保护本金',
  },
];

export default function HomePage() {
  return (
    <Space
      direction="vertical"
      size={16}
      style={{ display: 'flex', alignItems: 'stretch', width: '100%', maxWidth: 1240, margin: '0 auto' }}
    >
      <Card>
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Space wrap size={6}>
            <Tag color="blue">Pentad</Tag>
            <Tag>ETF 日度复盘</Tag>
            <Tag>宏观驱动</Tag>
            <Tag color="orange">不自动交易</Tag>
          </Space>
          <Title level={2} style={{ margin: 0 }}>
            先看宏观，再决定进攻还是防御
          </Title>
          <Paragraph style={{ fontSize: 16, margin: 0 }}>
            Pentad 用日频数据量化市场状态：沪深300 趋势 + 全市场 ETF 赚钱效应，判断当前是牛市还是熊市；
            牛市进攻，熊市防御。
          </Paragraph>
          <Text strong style={{ fontSize: 15 }}>
            宏观定状态，状态定策略；牛市赚超额，熊市守本金。
          </Text>
          <Alert
            type="warning"
            showIcon
            message="这是研究与复盘工具，不是投资建议，也不执行交易。历史收益不代表未来。"
          />
          <Space wrap size={8}>
            <Link to={FOLLOW_PATH}><Button type="primary">跟投与回测</Button></Link>
            <Link to={TODAY_PATH}>
              <Button>查看今日市场</Button>
            </Link>
            <Link to={RECORDS_PATH}>
              <Button>查看历史记录</Button>
            </Link>
            <Link to={dataLibraryPath('etfs')}>
              <Button>浏览数据字典</Button>
            </Link>
          </Space>
        </Space>
      </Card>

      <Card
        title="1 · 宏观分析：量化牛熊"
        extra={
          <Link
            to={`${DOCS_PATH}/macro-quadrant`}
            style={{ fontSize: 12, color: 'var(--pentad-blue)' }}
          >
            熊牛说明 →
          </Link>
        }
      >
        <Row gutter={[24, 16]}>
          {MACRO_INPUTS.map((item) => (
            <Col xs={24} sm={12} md={6} key={item.key}>
              <Text type="secondary">{item.label}</Text>
              <Title level={5} style={{ marginTop: 4 }}>
                {item.title}
              </Title>
              <Paragraph type="secondary" style={{ marginBottom: 0 }}>
                {item.body}
              </Paragraph>
            </Col>
          ))}
        </Row>
        <Divider style={{ margin: '16px 0' }} />
        <Text strong>危险象限 + 10日均上涨 ETF 占比 &gt; 35% → 熊市；已在防御中则 ≤ 30% 或危险解除才退出。</Text>
      </Card>

      <Card
        title="2 · 两套策略：进攻与防御"
        extra={
          <Link
            to={`${DOCS_PATH}/strategy-overview`}
            style={{ fontSize: 12, color: 'var(--pentad-blue)' }}
          >
            策略说明 →
          </Link>
        }
      >
        <Row gutter={[16, 16]}>
          {STRATEGIES.map((item) => (
            <Col xs={24} md={12} key={item.key}>
              <Card
                type="inner"
                size="small"
                style={{ height: '100%', borderTop: `3px solid ${item.accent}` }}
              >
                <Space direction="vertical" size={8} style={{ width: '100%' }}>
                  <Space wrap size={6}>
                    <Tag color={item.color}>{item.tag}</Tag>
                    <Text type="secondary">{item.tone}</Text>
                  </Space>
                  <Title level={4} style={{ margin: 0 }}>
                    {item.headline}
                  </Title>
                  <Paragraph type="secondary" style={{ marginBottom: 0 }}>
                    {item.body}
                  </Paragraph>
                  <Divider style={{ margin: '8px 0' }} />
                  <Space wrap size={8}>
                    <Text strong>{item.goal}</Text>
                    <Link
                      to={`${DOCS_PATH}/${item.key === 'attack' ? 'attack-factors' : 'defense-factors'}`}
                      style={{ fontSize: 12, color: 'var(--pentad-blue)' }}
                    >
                      因子说明 →
                    </Link>
                  </Space>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      </Card>

      <Card title="3 · 核心执行：状态决定策略">
        <Row gutter={[16, 16]}>
          <Col xs={24} md={12}>
            <Card
              size="small"
              style={{
                height: '100%',
                background: 'var(--pentad-danger-bg)',
                borderColor: 'var(--pentad-danger-border)',
              }}
            >
              <Space wrap size={8}>
                <Tag color="red">牛市</Tag>
                <Text type="secondary">→</Text>
                <Text strong>进攻策略</Text>
                <Text type="secondary">→</Text>
                <Text strong>捕捉超额收益</Text>
              </Space>
            </Card>
          </Col>
          <Col xs={24} md={12}>
            <Card
              size="small"
              style={{
                height: '100%',
                background: 'var(--pentad-warning-bg)',
                borderColor: 'var(--pentad-amber)',
              }}
            >
              <Space wrap size={8}>
                <Tag color="orange">熊市</Tag>
                <Text type="secondary">→</Text>
                <Text strong>防御策略</Text>
                <Text type="secondary">→</Text>
                <Text strong>尽全力保护本金</Text>
              </Space>
            </Card>
          </Col>
        </Row>
        <Divider style={{ margin: '14px 0 10px' }} />
        <Space direction="vertical" size={6} style={{ width: '100%' }}>
          <Space wrap size={8}>
            <Tag color="blue">执行节奏</Tag>
            <Text strong style={{ fontSize: 15 }}>
              5 个交易日一个轮回，不是每天调仓
            </Text>
          </Space>
          <Paragraph type="secondary" style={{ marginBottom: 0 }}>
            调仓日按固定网格排列：每隔 5 个交易日到一个节点，节点日重新排名、集中换一次仓，
            节点之间持仓不变。日频换仓的换手和摩擦太高，20 个交易日又太慢；5 天是信号衰减、
            交易成本与调仓频率的折中，再配合「已持有跌出前 15 名才卖」的缓冲带，避免每天追涨杀跌。
          </Paragraph>
          <Text type="secondary" style={{ fontSize: 12 }}>
            例外：由牛转熊当天立即切防御；由熊转牛则等下一个节点再切回进攻。
          </Text>
        </Space>
        <Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          先定状态，再选策略；不预测单日涨跌，只跟随市场状态。
        </Paragraph>
      </Card>

      <Card size="small">
        <Space wrap split={<Divider type="vertical" />}>
          <Link to={TODAY_PATH}>今日看板</Link>
          <Link to={RECORDS_PATH}>记录</Link>
          <Link to={dataLibraryPath('etfs')}>数据字典</Link>
          <Link to={CALENDAR_PATH}>交易日历</Link>
          <Link to={OPS_PATH}>数据链路</Link>
          <Text type="secondary">数据来自本地 SQLite，研究与复盘用途。</Text>
        </Space>
      </Card>
    </Space>
  );
}
