import { Alert, Card, Empty, Space, Tag, Tooltip, Typography } from 'antd';
import type { TodayMode, TodaySession, TodayStatus } from '@pentad/api/types/today';

const SESSION_META: Record<TodaySession, { text: string; color: string }> = {
  pre_open: { text: '盘前', color: 'default' },
  open: { text: '交易中', color: 'processing' },
  lunch: { text: '午间休市', color: 'gold' },
  closed: { text: '已收盘', color: 'default' },
  non_trading: { text: '非交易日', color: 'default' },
};

const MODE_META: Record<TodayMode, { text: string; color: string }> = {
  settled: { text: '今日已结算', color: 'green' },
  intraday: { text: '盘中快照', color: 'processing' },
  pending_settlement: { text: '盘后待结算', color: 'gold' },
  carried: { text: '沿用上一交易日', color: 'gold' },
};

function refreshText(status: TodayStatus): string {
  const interval = status.sample_interval_sec ?? 60;
  const sample = `行情、宏观、排名与策略预估每 ${interval} 秒统一刷新`;
  const ranking = status.ranking_interval_sec === interval ? '' : `，排名快照每 ${status.ranking_interval_sec} 秒生成`;
  const next =
    status.sampling_active && status.next_sample_at_ms != null
      ? `；下一次采样 ${new Date(status.next_sample_at_ms).toLocaleTimeString('zh-CN', {
          hour12: false,
        })}`
      : '';
  return `${sample}${ranking}，已结算数据不再变化${next}。持仓始终取自最近一次正式记录，盘中不变。`;
}

/** 今日页顶部时间条：一行回答“现在是什么时段、看到的是哪类数据”。 */
export default function TodayStatusBar({
  status,
  loading,
  error,
}: {
  status?: TodayStatus;
  loading?: boolean;
  error?: unknown;
}) {
  if (error) {
    return <Alert type="error" showIcon message="今日状态加载失败" description={String(error)} />;
  }
  if (!status) {
    return (
      <Card size="small" loading={loading}>
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无状态数据" />
      </Card>
    );
  }
  const session = SESSION_META[status.session] ?? SESSION_META.non_trading;
  const mode = MODE_META[status.mode] ?? MODE_META.carried;

  return (
    <Card size="small" loading={loading}>
      <Space wrap size={[16, 8]} align="center">
        <Typography.Text strong>服务器时间 {status.server_now}</Typography.Text>
        <Tag color={session.color}>{session.text}</Tag>
        <Tag color={mode.color}>{mode.text}</Tag>
        <Typography.Text type="secondary">正式记录 {status.official_date ?? '—'}</Typography.Text>
        <Typography.Text type="secondary">数据日 {status.data_date ?? '—'}</Typography.Text>
        <Typography.Text type="secondary">
          快照 {status.snapshot_at ?? status.snapshot_date ?? '—'}
        </Typography.Text>
        <Tooltip title={refreshText(status)}>
          <Typography.Text type="secondary" style={{ cursor: 'help', fontSize: 12 }}>
            刷新口径
          </Typography.Text>
        </Tooltip>
      </Space>
    </Card>
  );
}
