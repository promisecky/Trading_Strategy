import { Card, Col, Row, Space, Table, Tag, Typography } from 'antd';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

interface PipelineStep {
  no: string;
  cond: string;
  action: string;
  note: string;
  reason: string;
  tone: 'act' | 'hold' | 'alert';
}

const ATTACK_PIPELINE: PipelineStep[] = [
  {
    no: '①',
    cond: '判熊？（危险象限 且 up10 > 35%）',
    action: '⚡ 当天切防御',
    note: '唯一不看日历的路，收盘就跑',
    reason: 'defense_enter',
    tone: 'act',
  },
  {
    no: '②',
    cond: '换仓日？（i % 6 == 4）',
    action: '🔁 换票：重选 TOP5',
    note: '还在前 15 名的旧票不动；出清日照常走到这',
    reason: 'attack_rotate',
    tone: 'act',
  },
  {
    no: '③',
    cond: '拆分 T+1 打到持仓？',
    action: '⚠️ 插队强换',
    note: '剔除被惩罚的票，按当日排名补足 TOP5',
    reason: 'split_clean',
    tone: 'alert',
  },
  {
    no: '④',
    cond: '以上都不是',
    action: '⏸ 持有不动',
    note: '持仓随价格漂移，零交易',
    reason: 'attack_hold',
    tone: 'hold',
  },
];

const DEFENSE_PIPELINE: PipelineStep[] = [
  {
    no: '①',
    cond: '判熊？（危险象限 且 up10 > 30%）',
    action: '🛡️ 守：换仓日再平衡，否则持有不动',
    note: '出防门更窄：恐慌要深到 30% 以下（或危险解除）才进入第②步',
    reason: 'defense_rebalance / defense_hold',
    tone: 'hold',
  },
  {
    no: '②',
    cond: '非熊 且 偶数日？（i % 2 == 0）',
    action: '🏃 切进攻',
    note: '非熊 = 象限解除，或危险但 up10 ≤ 30%（恐慌出清）',
    reason: 'defense_exit',
    tone: 'act',
  },
  {
    no: '③',
    cond: '非熊 但 奇数日',
    action: '⏸ 持有不动',
    note: '顶多提示“宏观转牛，等偶数日”',
    reason: 'defense_hold_bull',
    tone: 'hold',
  },
];

const TONE_COLOR: Record<PipelineStep['tone'], string> = {
  act: 'var(--pentad-up)',
  alert: 'var(--pentad-amber, #d48806)',
  hold: 'var(--pentad-muted, #8c8c8c)',
};

const CODE_MAP = [
  ['先翻译：判熊公式', 'engine/regime.py · hysteresis_regime()', '35/30 两个常数在 core/contracts.py'],
  ['日历：换仓日 / 偶数日', 'engine/calendar.py · is_rebalance_node() / is_entry_node()', '6k+4 恒为偶数，轮动日是偶数日子集'],
  ['进攻①②④ / 防御①②③', 'engine/decision.py · decide_day()', 'return 顺序 = 流水线顺序'],
  ['进攻③ 插队', 'engine/step.py · _decide_today()', '唯一编外分支：把 attack_hold 覆盖为 split_clean'],
  ['串联：翻译→日历→决策→插队', 'engine/step.py · step_day()', '第 3 层入口，政策可注入'],
];

function PipelineLane({
  title,
  sub,
  steps,
}: {
  title: string;
  sub: string;
  steps: PipelineStep[];
}) {
  return (
    <Card
      size="small"
      title={
        <Space direction="vertical" size={0}>
          <Text strong>{title}</Text>
          <Text type="secondary" style={{ fontSize: 11, fontWeight: 400 }}>
            {sub}
          </Text>
        </Space>
      }
      style={{ height: '100%' }}
    >
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        {steps.map((step) => (
          <div key={step.no} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
            <Text style={{ color: TONE_COLOR[step.tone], fontWeight: 700, lineHeight: '20px' }}>
              {step.no}
            </Text>
            <div style={{ flex: 1, minWidth: 0 }}>
              <Text style={{ fontSize: 12.5 }} type="secondary">
                {step.cond}
              </Text>
              <div>
                <Text strong style={{ fontSize: 13, color: TONE_COLOR[step.tone] }}>
                  {step.action}
                </Text>
              </div>
              <Text type="secondary" style={{ fontSize: 11.5 }}>
                {step.note}
              </Text>
              <div>
                <Text code style={{ fontSize: 10.5 }}>
                  {step.reason}
                </Text>
              </div>
            </div>
          </div>
        ))}
      </Space>
    </Card>
  );
}

export default function DecisionPipeline() {
  return (
    <div>
      <ArticleTitle
        title="决策流水线：每天收盘只问几个问题"
        lead="全天候引擎的全部日常决策，可以压缩成一次翻译加两条问题流水线。这一页不解释为什么这样设计（见《能力与设计原因》），只给你一张能直接照着执行的图：先分持仓，再按顺序提问，命中第一个“是”就干活，走到底就持有不动。"
      />

      <Section title="1. 先翻译：今天算熊吗？">
        <Card
          size="small"
          style={{
            background: 'var(--pentad-table-head)',
            borderColor: 'var(--pentad-border)',
          }}
        >
          <Space direction="vertical" size={4}>
            <Text strong style={{ fontSize: 13 }}>
              判熊 = 危险象限（HS300 &lt; MA250 且 breadth60 &lt; 30%）且 up10 &gt; 本侧线
            </Text>
            <Text style={{ fontSize: 12.5 }}>
              本侧线：进攻用 <Tag color="red">35%</Tag>，防御用 <Tag color="orange">30%</Tag>
            </Text>
            <Text type="secondary" style={{ fontSize: 12 }}>
              危险象限内但 up10 ≤ 本侧线 = 恐慌出清 = 不算熊：进攻方拒绝卖在坑里，防御方据此打开退防的门。
              30%~35% 是滞回灰区——两个方向都不放行，原地冻结。up10 缺失时按判熊处理。
            </Text>
          </Space>
        </Card>
        <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>
          为什么两条线不一样？因为“减仓避险”和“加仓冒险”的证据门槛不同：不卖只需要一点恐慌就豁免，
          买回必须等到极端投降。滞回不是宏观的属性，是策略的偏好——所以它住在这里，不住在宏观数据里。
        </Paragraph>
      </Section>

      <Section title="2. 两条流水线：命中第一个“是”就干活">
        <Row gutter={[12, 12]}>
          <Col xs={24} md={12}>
            <PipelineLane
              title="进攻 —— 跑 · 换 · 插 · 睡"
              sub="从头到尾与偶数日无关"
              steps={ATTACK_PIPELINE}
            />
          </Col>
          <Col xs={24} md={12}>
            <PipelineLane
              title="防御 —— 守 · 等 · 睡"
              sub="熊看 6 日网格，非熊等偶数日"
              steps={DEFENSE_PIPELINE}
            />
          </Col>
        </Row>
        <Paragraph style={{ marginTop: 12, marginBottom: 0 }}>
          <Text strong>现金</Text>（第三种状态）：全天候只在 2015 年历史首日用到一次；
          伴生策略「牛攻熊空」熊市常驻现金——判熊时连偶数日也不进（bear_cash_hold），转牛后按偶数日建仓。
        </Paragraph>
      </Section>

      <Section title="3. 日历：两条网格钉死在序号上">
        <Space direction="vertical" size={6}>
          <Text>
            · <Text strong>换仓日</Text>：交易日序号 % 6 == 4（首个 2015-01-09）——管同状态换票（进攻换标的、防御再平衡）；
          </Text>
          <Text>
            · <Text strong>偶数日</Text>：序号 % 2 == 0——管跨状态切换（防御转攻、现金建仓）；
          </Text>
          <Text>
            · <Text strong>子集性质</Text>：6k+4 恒为偶数，所以每个换仓日必然也是偶数日；防御转攻只需盯偶数日一条闸；
          </Text>
          <Text>
            · <Text strong>不被移动</Text>：切防、切攻、拆分插队等临时交易都不改变后续网格位置。
          </Text>
        </Space>
        <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>
          一句话读法：<Text strong>熊只挡一条路（当天逃），非熊只开两扇门（%6 换票、偶数跨态）；
          35/30 决定你离门有多远，日历决定门哪天开。</Text>
        </Paragraph>
      </Section>

      <Section title="4. 对照代码：每一格都能查到落点">
        <Paragraph type="secondary">
          流水线不是比喻，是 <Text code>engine/decision.py</Text> 里 <Text code>decide_day()</Text> 的字面翻译：
          每个编号对应一个提前 return。核对任何一天的引擎行为：记录页看 reason → 回本页找编号 → 去代码对行号。
        </Paragraph>
        <Table
          size="small"
          pagination={false}
          rowKey={(row) => row.a}
          dataSource={CODE_MAP.map(([a, b, c]) => ({ a, b, c }))}
          columns={[
            { title: '流水线位置', dataIndex: 'a', width: 220 },
            { title: '代码落点', dataIndex: 'b' },
            { title: '备注', dataIndex: 'c', width: 300 },
          ]}
        />
        <Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>
          流水线只回答“今天动不动、往哪动”；<Text strong>动多少</Text>由三层仓位阀门决定
          （波动率路径 × 主题过热 × 拆分共识），<Text strong>买什么</Text>由进攻/防御排名决定——
          三者互不越界，阀门信号每天更新但只在动手那格成交。
        </Paragraph>
      </Section>
    </div>
  );
}
