import { Alert, Space, Typography } from 'antd';
import MarketLessonChart from '../components/MarketLessonChart';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

export default function LessonWukong() {
  return (
    <div>
      <ArticleTitle
        title="勿空（悟空）：熊市里，空仓不是答案"
        lead="熊市里最直觉的动作是空仓。但空仓要求你两次都对：卖在对的地方，还要买回在对的地方。防御不是空仓；它保留 40% 权益和 60% 国债，让你在熊市里仍有收益来源，也不错过牛熊转换的启动段。"
      />
      <MarketLessonChart windowKey="2024" />

      <Section title="1. 空仓要求两次都对">
        <Paragraph>
          2024 年就是例子：红色危险区间内空仓，确实躲过了 6–9 月的下跌，
          但也放弃了防御组合在 1–2 月的正收益；等到危险解除再回到进攻，
          全年 +36.9%，并没有跑赢全天候的 +41.1%，最大回撤反而相近（-9.1% vs -9.0%）。
          空仓者赢在卖出，却还要再赌一次买回——两次都要对，才算真正躲过。
        </Paragraph>
        <Paragraph>
          防御策略保留了 40% 权益，所以它一直在场。它不要求你预测底部，
          只要求你在风险确认后换成更抗跌的资产；反弹来时，它不会满仓，但也不会完全错过。
        </Paragraph>
        <Alert
          type="warning"
          showIcon
          message="空仓躲过了下跌，也放弃了熊市里的收益来源"
          description="现金的 0% 看起来安全，但它同时意味着 0 参与。2024 年红色区间空仓全年 +36.9%，全天候 +41.1%，最大回撤都在 -9% 左右；空仓没有换来更好的风险收益比。"
        />
      </Section>

      <Section title="2. 防御不是空仓">
        <Paragraph>
          防御期仍然是 40% 动态权益 + 60% 国债。权益部分负责保留参与度，
          国债部分负责降低波动；它不是把仓位清零，而是把组合从高波资产换成低波资产。
        </Paragraph>
        <Paragraph>
          这也是“熊市收益”的来源：防御组合争取的是熊市中的相对收益和更小回撤，
          而不是现金的 0%。它不保证正收益，权益会跌，国债也会有小幅波动；
          但它让你保持在场，而不是把判断全部押在“什么时候买回来”上。
        </Paragraph>
      </Section>

      <Section title="3. 悟空：完美择时是幻觉">
        <Paragraph>
          “悟空”不是看空一切，而是看空“我能精准抄底逃顶”的幻觉。
          没有人知道底在哪里，也没有人知道反转会在哪一天发生；
          追求零暴露，往往换来零参与。
        </Paragraph>
        <Paragraph>
          空仓是一种全有或全无的判断：要么全对，要么全错。
          防御是一种有结构的参与：跌得少一点，反弹时也在场。前者考验预测，后者考验纪律。
        </Paragraph>
      </Section>

      <Section title="4. 具体动作">
        <Space direction="vertical" size={6}>
          <Text>· 区分“防御”和“空仓”：防御是换资产，不是清仓。</Text>
          <Text>· 保留最低限度的权益暴露，用国债做风险缓冲。</Text>
          <Text>· 不要等“危险完全解除”才回来；确认时，反弹往往已经启动。</Text>
          <Text>· 接受防御的代价：反弹时可能跑输，但比空仓更不容易错过。</Text>
        </Space>
      </Section>

      <Section title="5. 自检">
        <Space direction="vertical" size={6}>
          <Text>· 我是在防御，还是在赌自己能在更低点买回来？</Text>
          <Text>· 如果明天反转，我的组合里有东西在场吗？</Text>
          <Text>· 我追求的是“不亏”，还是“每一段都不错过”？两者不能同时成立。</Text>
        </Space>
      </Section>
    </div>
  );
}
