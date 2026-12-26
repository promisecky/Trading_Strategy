import { App as AntdApp, Button, Card, DatePicker, Space, Tag, Typography } from 'antd';
import type { Dayjs } from 'dayjs';
import { useState } from 'react';
import { backfillShares } from '@pentad/features/ops/api';
import { useOpsStatus, useRunOpsTask } from '@pentad/features/ops/useOps';

/** ETF 冷库的独立维护动作：份额 T+1 回补，不参与今日盘后链。 */
export default function EtfMaintenanceCard() {
  const { message } = AntdApp.useApp();
  const { data } = useOpsStatus();
  const [date, setDate] = useState<Dayjs | null>(null);
  const runShares = useRunOpsTask<{ date?: string }>(backfillShares);

  const active = data?.tasks.active;
  const busy = Boolean(active) || runShares.isPending;

  const submit = () => {
    runShares.mutate(
      { date: date?.format('YYYY-MM-DD') },
      {
        onSuccess: (res) => message.success(`份额回补任务已提交：${res.task_id}`),
        onError: (error) => message.error(`份额回补提交失败：${String(error)}`),
      },
    );
  };

  return (
    <Card size="small" title="ETF 份额回补 · 独立 T+1 任务" extra={<Tag>不参与今日盘后链</Tag>}>
      <Space wrap size={12}>
        <DatePicker
          allowClear
          placeholder="份额日期（默认上一交易日）"
          value={date}
          onChange={setDate}
        />
        <Button loading={runShares.isPending} disabled={busy} onClick={submit}>
          补全份额
        </Button>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          当前份额截至 {data?.watermarks?.shares ?? '—'}；周五份额在周六 00:10 由调度器回补。
        </Typography.Text>
        {active && (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            当前任务：{active.task}（{active.status}）
          </Typography.Text>
        )}
      </Space>
    </Card>
  );
}
