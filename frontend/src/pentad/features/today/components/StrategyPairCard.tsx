import { Card, Col, Row, Space, Typography } from 'antd';
import type { ReactNode } from 'react';

/**
 * 今日页策略分组外卡：把同一策略的「当前持仓」与「最近一次换仓」包在一张卡片里，
 * 与另一套策略通过外卡边界明确区分；内部仍复用 HoldingsCard / RebalanceCard。
 */
export default function StrategyPairCard({
  title,
  tags,
  note,
  children,
}: {
  title: string;
  tags?: ReactNode;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Card
      size="small"
      className="strategy-pair-card"
      title={
        <Space wrap size={8}>
          <Typography.Text strong>{title}</Typography.Text>
          {tags}
        </Space>
      }
    >
      {note ? <div className="strategy-pair-card__note">{note}</div> : null}
      <Row gutter={[12, 12]} align="stretch">
        {children}
      </Row>
    </Card>
  );
}

/** 策略外卡内部左右并排的子卡列（桌面 12/12，移动端 24 堆叠）。 */
export function StrategyPairCol({ children }: { children: ReactNode }) {
  return (
    <Col xs={24} xl={12}>
      {children}
    </Col>
  );
}
