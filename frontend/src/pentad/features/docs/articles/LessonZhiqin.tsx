import { Alert, Space, Typography } from 'antd';
import MarketLessonChart from '../components/MarketLessonChart';
import { ArticleTitle, Section } from './ArticleParts';

const { Paragraph, Text } = Typography;

export default function LessonZhiqin() {
  return (
    <div>
      <ArticleTitle
        title="智勤（智擒）：牛熊长度不可知，过程可以经营"
        lead="牛熊的长度不可预测。不要妄断，也不要妄信他人，更不要妄臆。能做的不是预测终点，而是根据已经确认的市场形态，反复调整策略、调整预期和投资目标；等机会出现时，用规则去“擒”，而不是用情绪去“赌”。"
      />
      <MarketLessonChart windowKey="2021-2024" />

      <Section title="1. 三种“妄”">
        <Space direction="vertical" size={8}>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>妄断</Text>：用自己的感觉判断牛熊长度——“这次最多再跌两个月”“牛市才刚开始”。
            感觉不是数据，时间长度更不是。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>妄信</Text>：把别人的宏观叙事当成仓位依据。别人不承担你的回撤，
            也不为你的买回点负责。
          </Paragraph>
          <Paragraph style={{ margin: 0 }}>
            <Text strong>妄臆</Text>：用“这次不一样”或“这次会很快结束”来安慰自己。
            市场不需要符合你的剧本，它只会继续走自己的路径。
          </Paragraph>
        </Space>
      </Section>

      <Section title="2. 同一轮熊市，节奏完全不同">
        <Paragraph>
          2021–2024 年这段长熊就是例子：2021 年 9–10 月触发了 2 次危险信号，
          每次只持续 1 个交易日；2022 年 1 月 11 日那次也只持续了 1 天，
          随后 1 月 13 日那次却一直持续到 5 月 30 日。
          事前没有人能分清“假摔”还是“真破位”，也没有人知道哪一次会拖很久。
        </Paragraph>
        <Paragraph>
          如果靠预测牛熊长度，你会在这两种节奏里反复被打脸：
          短触发时刚切防御就反弹，长熊时又容易过早放松。市场不是按长度出牌的，
          它按自己的形态出牌。
        </Paragraph>
      </Section>

      <Section title="3. 规则不消除噪声，只把噪声压缩成少数决策">
        <Paragraph>
          逐日看，危险信号会反复开关；节点锁定后，实际防御切换会被压缩。
          规则不能消除噪声，它只是把“每天都要做一次情绪决策”压缩成“少数几次按规则做的决策”。
          代价是反转时慢半拍；收益是不被每一次波动牵着走。
        </Paragraph>
        <Alert
          type="info"
          showIcon
          message="不要预测牛熊长度，只跟随已经确认的市场形态"
          description="四象限负责回答“现在是什么状态”，规则负责回答“什么时候调整”。两件事分开，才不会被“还要跌多久”这种问题困住。"
        />
      </Section>

      <Section title="4. 反复调整，不是反复交易">
        <Space direction="vertical" size={6}>
          <Text>· 调整策略：非熊市用进攻，熊市用防御。</Text>
          <Text>· 调整预期：牛市目标超额收益，熊市目标回撤可控；不要用同一个收益目标要求所有季节。</Text>
          <Text>· 调整投资目标：从“今年赚多少”换成“这个回撤我能不能承受、还能不能留在场上”。</Text>
          <Text>· 按固定节点复核，不在盘中情绪化操作；防御可以即时进入，退出等节点确认。</Text>
        </Space>
      </Section>

      <Section title="5. 最终有所收获">
        <Paragraph>
          “智勤”是勤于复核、勤于修正；“智擒”是用规则去捕捉自己能把握的机会，
          而不是试图抓住每一次波动。最终的收获不一定体现在每一段都赚钱，
          而是你还在场上，复利还有机会发生，下一次机会来临时你还有仓位和心态。
        </Paragraph>
        <Paragraph type="secondary" style={{ marginBottom: 0 }}>
          市场不是一道有标准答案的题，而是一段需要不断修正的过程。
          接受自己不知道牛熊会走多久，才有可能把注意力放回今天该做什么。
        </Paragraph>
      </Section>

      <Section title="6. 自检">
        <Space direction="vertical" size={6}>
          <Text>· 我是在预测牛熊长度，还是在跟随已确认的状态？</Text>
          <Text>· 我是否因为别人的观点而改变仓位？</Text>
          <Text>· 我现在的收益目标，和当前市场季节匹配吗？</Text>
          <Text>· 如果这段行情再持续半年，我的组合和心态还能撑住吗？</Text>
        </Space>
      </Section>
    </div>
  );
}
