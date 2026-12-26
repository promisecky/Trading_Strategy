import { Alert, Card, Col, Progress, Row, Space, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';
import type { OpsSchedule, OpsScheduleJob } from './types';
import { useOpsSchedule } from './useOps';

const STATUS_META: Record<string, { text: string; color: string }> = {
  running: { text: '运行中', color: 'processing' },
  queued: { text: '排队中', color: 'orange' },
  failed: { text: '上次失败', color: 'red' },
  done: { text: '上次完成', color: 'green' },
  idle: { text: '等待', color: 'default' },
};

const LAST_STATUS_LABEL: Record<string, string> = {
  running: '运行中',
  queued: '排队中',
  failed: '失败',
  done: '完成',
};

function pad(value: number): string {
  return String(value).padStart(2, '0');
}

function formatCountdown(totalSeconds: number): string {
  const seconds = Math.max(0, Math.ceil(totalSeconds));
  if (seconds >= 86400) {
    const days = Math.floor(seconds / 86400);
    const hours = Math.floor((seconds % 86400) / 3600);
    return `${days}天 ${hours}小时`;
  }
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(rest)}`
    : `${pad(minutes)}:${pad(rest)}`;
}

function formatElapsed(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  return `${pad(Math.floor(seconds / 60))}:${pad(seconds % 60)}`;
}

function statusTag(job: OpsScheduleJob) {
  const meta = STATUS_META[job.status] ?? STATUS_META.idle;
  return <Tag color={meta.color}>{meta.text}</Tag>;
}

function JobCard({ job, elapsedSinceFetch }: { job: OpsScheduleJob; elapsedSinceFetch: number }) {
  const remaining =
    job.seconds_until_next == null
      ? null
      : Math.max(0, job.seconds_until_next - elapsedSinceFetch);
  const activeElapsed =
    job.active_elapsed_sec == null ? null : job.active_elapsed_sec + elapsedSinceFetch;
  const active = job.active;
  const isQueued = active?.status === 'queued';
  const countdownPercent =
    remaining != null && job.cycle_seconds
      ? Math.max(0, Math.min(100, (remaining / job.cycle_seconds) * 100))
      : null;
  const due = remaining != null && remaining < 1;

  return (
    <Card size="small" className="ops-schedule-card">
      <div className="ops-schedule-head">
        <div>
          <Typography.Title level={5} style={{ margin: 0 }}>
            {job.name}
          </Typography.Title>
          <Typography.Text type="secondary" style={{ fontSize: 11 }}>
            调度任务名：{job.task_name}
          </Typography.Text>
        </div>
        {statusTag(job)}
      </div>

      <div className="ops-schedule-section">
        <Typography.Text strong style={{ fontSize: 12 }}>
          {job.schedule}
        </Typography.Text>
        <Typography.Text type="secondary" style={{ display: 'block', fontSize: 11 }}>
          {job.schedule_detail}
        </Typography.Text>
      </div>

      <div className="ops-schedule-next">
        <Typography.Text strong style={{ fontSize: 12 }}>
          下次执行 {job.next_run_at ?? '—'}
        </Typography.Text>
        <Typography.Text type={due ? 'warning' : 'secondary'} style={{ fontSize: 12 }}>
          {remaining == null
            ? '—'
            : due
              ? '即将执行'
              : `倒计时 ${formatCountdown(remaining)}`}
        </Typography.Text>
      </div>

      {active ? (
        <div className="ops-schedule-running">
          <Progress
            percent={100}
            status={isQueued ? 'normal' : 'active'}
            showInfo={false}
            strokeColor="var(--pentad-blue)"
          />
          <Typography.Text style={{ display: 'block', fontSize: 12, marginTop: 4 }}>
            {isQueued
              ? '已提交，等待 TaskRunner 执行'
              : `运行中 · 已运行 ${formatElapsed(activeElapsed ?? 0)}`}
            {active.detail ? ` · ${active.detail}` : ''}
          </Typography.Text>
        </div>
      ) : countdownPercent != null ? (
        <Progress
          percent={Number(countdownPercent.toFixed(1))}
          showInfo={false}
          strokeColor="var(--pentad-blue)"
          style={{ marginTop: 8 }}
        />
      ) : null}

      {job.last && !active ? (
        <Typography.Text type="secondary" style={{ display: 'block', fontSize: 11, marginTop: 4 }}>
          上次：{LAST_STATUS_LABEL[job.last.status ?? ''] ?? job.last.status ?? '—'} ·{' '}
          {job.last.finished_at ?? job.last.started_at ?? '—'}
          {job.last.error ? ` · ${job.last.error}` : ''}
        </Typography.Text>
      ) : null}

      <div className="ops-schedule-section">
        <Typography.Text strong style={{ display: 'block', fontSize: 12, marginBottom: 4 }}>
          会做什么
        </Typography.Text>
        <Typography.Paragraph style={{ margin: 0, fontSize: 12 }}>
          {job.action}
        </Typography.Paragraph>
      </div>

      <div className="ops-schedule-section">
        <Typography.Text strong style={{ display: 'block', fontSize: 12, marginBottom: 4 }}>
          写入数据
        </Typography.Text>
        <Space wrap size={[4, 4]}>
          {job.tables.map((table) => (
            <Tag key={table} className="ops-schedule-table">
              {table}
            </Tag>
          ))}
        </Space>
      </div>

      <div className="ops-schedule-section">
        <Typography.Text strong style={{ display: 'block', fontSize: 12, marginBottom: 4 }}>
          Python 真正执行方法
        </Typography.Text>
        <Typography.Text code className="ops-schedule-code">
          {job.python_method}
        </Typography.Text>
        {job.python_impl.length > 0 ? (
          <Typography.Text type="secondary" className="ops-schedule-impl">
            内部调用：{job.python_impl.join(' → ')}
          </Typography.Text>
        ) : null}
      </div>
    </Card>
  );
}

function ScheduleSummary({ data }: { data: OpsSchedule }) {
  const scheduler = data.scheduler;
  const activeMatched = data.jobs.some((job) => job.active);
  return (
    <>
      <Card
        size="small"
        title="定时任务 · 调度概览"
        extra={<Typography.Text type="secondary">服务端时间 {data.server_now}</Typography.Text>}
      >
        <Space wrap size={16}>
          <Tag color={scheduler.enabled ? 'green' : 'default'}>
            调度开关 {scheduler.enabled ? '开' : '关'}
          </Tag>
          <Tag color={scheduler.started ? 'green' : 'default'}>
            调度线程 {scheduler.started ? '运行中' : '未启动'}
          </Tag>
          <Tag color={scheduler.lock_held ? 'blue' : 'default'}>
            跨进程锁 {scheduler.lock_held ? '已持有' : '未持有'}
          </Tag>
          <Typography.Text type="secondary">
            最近盘中快照 {scheduler.last_snapshot_at ?? '—'}
          </Typography.Text>
        </Space>
        <Typography.Paragraph type="secondary" style={{ margin: '10px 0 0', fontSize: 12 }}>
          倒计时按服务端时间计算；调度入口：{data.scheduler_entry}；所有任务由 TaskRunner
          串行执行，执行历史写入 <Typography.Text code>{data.task_log}</Typography.Text>。
        </Typography.Paragraph>
        {!scheduler.started && (
          <Alert
            type="warning"
            showIcon
            style={{ marginTop: 10 }}
            message="调度线程未启动，定时任务不会自动触发"
            description="请检查 PENTAD_ENABLE_SCHEDULER 与 scheduler.lock；仍可在各数据页手动触发。"
          />
        )}
        {scheduler.last_error && (
          <Alert type="error" showIcon style={{ marginTop: 10 }} message={scheduler.last_error} />
        )}
        {data.active_task && !activeMatched && (
          <Alert
            type="info"
            showIcon
            style={{ marginTop: 10 }}
            message={`当前有其他任务运行：${data.active_task.task ?? data.active_task.task_key}`}
            description={data.active_task.detail ?? data.active_task.task_key}
          />
        )}
      </Card>
    </>
  );
}

export default function ScheduledTasksTab() {
  const { data, error, isLoading, dataUpdatedAt } = useOpsSchedule();
  const [tick, setTick] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setTick(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  if (error) {
    return <Alert type="error" showIcon message="定时任务加载失败" description={String(error)} />;
  }
  if (!data) {
    return <Card size="small" loading={isLoading} />;
  }

  const elapsedSinceFetch = dataUpdatedAt
    ? Math.max(0, (tick - dataUpdatedAt) / 1000)
    : 0;

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <ScheduleSummary data={data} />
      <Row gutter={[12, 12]}>
        {data.jobs.map((job) => (
          <Col xs={24} xl={12} key={job.key}>
            <JobCard job={job} elapsedSinceFetch={elapsedSinceFetch} />
          </Col>
        ))}
      </Row>
    </Space>
  );
}
