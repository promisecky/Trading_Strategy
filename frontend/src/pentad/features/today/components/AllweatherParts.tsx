import { Alert, Col, Row, Space, Statistic, Typography } from 'antd';
import type { AllweatherWarning } from '@pentad/api/types/today';
import { fmtNum, fmtSignedPct, returnColor } from '@pentad/shared/format';
import { regimeColor, regimeText, stateColor, stateText } from './allweatherView';

/** 全天候摘要：状态、宏观、净值、当日收益。 */
export function AllweatherSummary({
  state,
  stateBefore,
  regime,
  nav,
  navStart,
  dayReturn,
  dayReturnTitle = '当日收益',
  unavailable,
}: {
  state?: string | null;
  stateBefore?: string | null;
  regime?: string | null;
  nav?: number | null;
  navStart?: number | null;
  dayReturn?: number | null;
  dayReturnTitle?: string;
  unavailable?: boolean;
}) {
  return (
    <Row gutter={[16, 16]}>
      <Col xs={12} md={6}>
        <Statistic
          title="组合状态"
          value={stateText(state)}
          valueStyle={{ color: stateColor(state) }}
          suffix={
            stateBefore && stateBefore !== state ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                （前 {stateText(stateBefore)}）
              </Typography.Text>
            ) : undefined
          }
        />
      </Col>
      <Col xs={12} md={6}>
        <Statistic title="宏观" value={regimeText(regime)} valueStyle={{ color: regimeColor(regime) }} />
      </Col>
      <Col xs={12} md={6}>
        <Statistic
          title="净值"
          value={nav ?? '—'}
          precision={4}
          suffix={
            navStart && nav ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                （昨 {fmtNum(navStart, 4)}）
              </Typography.Text>
            ) : undefined
          }
        />
      </Col>
      <Col xs={12} md={6}>
        <Statistic
          title={dayReturnTitle}
          value={unavailable ? '待行情更新' : fmtSignedPct(dayReturn)}
          valueStyle={unavailable ? undefined : { color: returnColor(dayReturn) }}
        />
      </Col>
    </Row>
  );
}

export function Warnings({ warnings }: { warnings?: AllweatherWarning[] }) {
  if (!warnings?.length) return null;
  return (
    <Alert
      type="warning"
      showIcon
      style={{ marginTop: 12 }}
      message="数据提示"
      description={
        <Space direction="vertical" size={2}>
          {warnings.map((item) => (
            <span key={item.code}>{item.text}</span>
          ))}
        </Space>
      }
    />
  );
}
