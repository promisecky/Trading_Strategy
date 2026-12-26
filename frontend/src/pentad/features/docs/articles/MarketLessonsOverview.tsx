import { Card, Col, Row, Space, Tag, Typography } from 'antd';
import lessonData from '../data/marketLessons.json';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

type LessonComparison = { key: string; return_pct: number };
type LessonWindow = { comparison: LessonComparison[] };

const LESSON_WINDOWS = (lessonData as unknown as { windows: Record<string, LessonWindow> }).windows;

function lessonReturn(windowKey: string, rowKey: string): string {
  const row = LESSON_WINDOWS[windowKey]?.comparison.find((item) => item.key === rowKey);
  if (!row) return '—';
  const sign = row.return_pct > 0 ? '+' : '';
  return `${sign}${row.return_pct.toFixed(1)}%`;
}

const LESSONS = [
  {
    key: 'zhizhi',
    tag: '知止（知耻）',
    color: 'red',
    scene: '利润回吐、宏观形态陡变',
    shift: '投资目标与心态',
    action: '从赚钱切换到保本',
  },
  {
    key: 'wukong',
    tag: '勿空（悟空）',
    color: 'orange',
    scene: '熊市亏损、想空仓避险',
    shift: '仓位结构',
    action: '从空仓切换到防御',
  },
  {
    key: 'zhiqin',
    tag: '智勤（智擒）',
    color: 'blue',
    scene: '牛熊反复、长度不可预测',
    shift: '决策方式',
    action: '从预测切换到跟随与调整',
  },
];

export default function MarketLessonsOverview() {
  return (
    <div>
      <ArticleTitle
        title="市场课：知止、勿空、智勤"
        lead="市场不会按教科书走。三张图讲的不是三个道理，而是同一个道在三种场景下的执行；普通人缺的往往不是道理，而是术法，以及术法产生的因果。"
      />

      <Section title="三课分别解决什么">
        <Row gutter={[12, 12]}>
          {LESSONS.map((item) => (
            <Col xs={24} md={8} key={item.key}>
              <Card size="small" style={{ height: '100%' }}>
                <Space direction="vertical" size={6}>
                  <Tag color={item.color}>{item.tag}</Tag>
                  <Text strong>{item.scene}</Text>
                  <Text type="secondary">换的是：{item.shift}</Text>
                  <Text>{item.action}</Text>
                </Space>
              </Card>
            </Col>
          ))}
        </Row>
      </Section>

      <Section title="三课不是三次操作，而是一套顺序">
        <Paragraph>
          <Text strong>知止</Text>先解决目标：现在到底是赚钱，还是保本？
          <Text strong>勿空</Text>再解决仓位：保本不等于空仓，防御仍然是持仓。
          <Text strong>智勤</Text>最后解决过程：不预测牛熊长度，按已经确认的市场形态反复调整。
        </Paragraph>
        <Paragraph>
          目标错了，仓位就会错；仓位错了，过程再勤奋也会变成频繁交易。
          三课的顺序不能反：先定目标，再定仓位，最后才是节奏。
        </Paragraph>
      </Section>

      <Section title="道、术、因果：三张图讲的是同一件事">
        <Paragraph>
          三课不是三个道理，而是同一个道在三种场景下的执行：
          不预测牛熊，按已经确认的市场形态应对。知止换目标，勿空换仓位，智勤换节奏。
        </Paragraph>
        <Paragraph>
          但道不能直接落地。普通人缺的往往不是“知止”这句话，而是术法：
          什么时候止？止了之后仓位放在哪里？下一次什么时候再动？
          所以前两篇先讲宏观四象限和两套策略，这一篇再用三张图把术法的因果摆出来。
        </Paragraph>
        <Row gutter={[12, 12]}>
          <Col xs={24} md={8}>
            <Card size="small" title="道 · 为什么" style={{ height: '100%' }}>
              <Text>知止、勿空、智勤。先定目标，再定仓位，最后定节奏。</Text>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card size="small" title="术 · 怎么做" style={{ height: '100%' }}>
              <Text>宏观四象限叠加恐慌出清过滤判断牛熊；牛市进攻、熊市防御；固定节点与风险条件执行。</Text>
            </Card>
          </Col>
          <Col xs={24} md={8}>
            <Card size="small" title="因果 · 做完会怎样" style={{ height: '100%' }}>
              <Space direction="vertical" size={4}>
                <Text>
                  2026：全天候 {lessonReturn('2026', 'allweather')} / 纯进攻{' '}
                  {lessonReturn('2026', 'attack')} / 沪深300 {lessonReturn('2026', 'hs300')}。
                </Text>
                <Text>
                  2024：全天候 {lessonReturn('2024', 'allweather')} / 熊市空仓{' '}
                  {lessonReturn('2024', 'bear_cash')} / 沪深300 {lessonReturn('2024', 'hs300')}。
                </Text>
                <Text>
                  2021–2024：全天候 {lessonReturn('2021-2024', 'allweather')} / 纯进攻{' '}
                  {lessonReturn('2021-2024', 'attack')} / 沪深300{' '}
                  {lessonReturn('2021-2024', 'hs300')}。
                </Text>
              </Space>
            </Card>
          </Col>
        </Row>
        <Paragraph style={{ marginBottom: 0 }}>
          心态不是靠道理撑住的，是靠术法反复产生可复现的结果撑住的。
          只讲道、不讲术，道会变成鸡汤；术的结果很惨，道也会被连带怀疑。
          道不会因为别人用错术法而消失，但一个人要相信道，最好自己走通一次“术法 → 因果”。
        </Paragraph>
      </Section>

      <Section title="为什么把市场课放在框架之后">
        <Paragraph>
          市场课放在框架之后，不是因为心态比方法重要，而是因为方法先成立，心态才有东西可依附。
          同样的行情，按术法做和不按术法做，结果差在哪里；规则可以帮你计算，
          但只有规则反复产生可复现的结果，心态才有立足点。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          不需要把这三课当成格言。把它们当成三次自检：目标有没有换？仓位是不是空了？过程是不是又在预测？
        </Paragraph>
      </Section>
    </div>
  );
}
