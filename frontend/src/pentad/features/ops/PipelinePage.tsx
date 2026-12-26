import { Alert, Card, Space, Table, Tag, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { Link } from 'react-router-dom';
import { CALENDAR_PATH, TODAY_PATH, dataLibraryPath } from '@pentad/app/routes';
import type { OpsTask } from '@pentad/features/ops/types';
import { useOpsStatus } from '@pentad/features/ops/useOps';

const WATERMARK_LABELS: Record<string, string> = {
  calendar: '交易日历',
  etf_daily: 'ETF 日线',
  shares: '份额',
  macro: '宏观事实',
  ranking_attack: '进攻排名',
  ranking_defense: '防御排名',
  allweather: '全天候日度',
};

function statusTag(status: string) {
  if (status === 'done') return <Tag color="green">完成</Tag>;
  if (status === 'failed') return <Tag color="red">失败</Tag>;
  if (status === 'running') return <Tag color="processing">运行中</Tag>;
  return <Tag color="orange">排队</Tag>;
}

/** 数据链路：跨数据集的调度、水位与任务历史；手动入口在对应数据页。 */
export default function PipelinePage() {
  const { data, isLoading } = useOpsStatus();
  const tasks = data?.tasks ?? { active: null, recent: [] };
  const active = tasks.active;
  const scheduler = data?.scheduler;
  const watermarks = data?.watermarks ?? {};

  const watermarkRows = Object.keys(WATERMARK_LABELS).map((dataset) => ({
    key: dataset,
    dataset,
    label: WATERMARK_LABELS[dataset],
    lastDate: watermarks[dataset] ?? null,
  }));

  const taskColumns: ColumnsType<OpsTask> = [
    { title: '任务', dataIndex: 'task', width: 120 },
    { title: '槽位', dataIndex: 'task_key', ellipsis: true },
    { title: '状态', dataIndex: 'status', width: 90, render: (value: string) => statusTag(value) },
    { title: '开始', dataIndex: 'started_at', width: 170 },
    { title: '结束', dataIndex: 'finished_at', width: 170 },
    {
      title: '详情',
      dataIndex: 'detail',
      ellipsis: true,
      render: (_value, row) => row.error ?? row.detail ?? '—',
    },
  ];

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card
        title="数据链路 · 运行状态"
        extra={<Typography.Text type="secondary">服务端时间 {data?.server_now ?? '—'}</Typography.Text>}
      >
        <Space wrap size={16}>
          <Tag color={scheduler?.enabled ? 'green' : 'default'}>
            调度开关 {scheduler?.enabled ? '开' : '关'}
          </Tag>
          <Tag color={scheduler?.started ? 'green' : 'default'}>
            调度线程 {scheduler?.started ? '运行中' : '未启动'}
          </Tag>
          <Tag color={scheduler?.lock_held ? 'blue' : 'default'}>
            跨进程锁 {scheduler?.lock_held ? '已持有' : '未持有'}
          </Tag>
          <Typography.Text type="secondary">
            最近盘中快照 {scheduler?.last_snapshot_at ?? '—'}
          </Typography.Text>
        </Space>
        {scheduler?.last_error && (
          <Alert type="error" showIcon style={{ marginTop: 12 }} message={scheduler.last_error} />
        )}
        {active && (
          <Alert
            type="info"
            showIcon
            style={{ marginTop: 12 }}
            message={`当前任务：${active.task}（${active.status}）`}
            description={active.detail ?? active.task_key}
          />
        )}
      </Card>

      <Card title="操作入口" extra={<Typography.Text type="secondary">按数据生命周期分区</Typography.Text>}>
        <Space wrap size={16}>
          <Link to={CALENDAR_PATH}>交易日历 · 刷新</Link>
          <Link to={TODAY_PATH}>今日数据 · 快照 / 盘后结算</Link>
          <Link to={dataLibraryPath('etfs')}>数据字典 · 全量重建 / 份额回补</Link>
        </Space>
        <Typography.Paragraph type="secondary" style={{ margin: '10px 0 0', fontSize: 12 }}>
          本页只保留跨数据集的观测和任务历史；写操作在对应的数据页执行。
        </Typography.Paragraph>
      </Card>

      <Card title="数据水位" extra={<Typography.Text type="secondary">最后成功写入日期</Typography.Text>}>
        <Table
          size="small"
          loading={isLoading}
          pagination={false}
          dataSource={watermarkRows}
          columns={[
            { title: '数据集', dataIndex: 'label' },
            { title: '标识', dataIndex: 'dataset' },
            { title: '最后写入', dataIndex: 'lastDate', render: (value: string | null) => value ?? '—' },
          ]}
        />
      </Card>

      <Card title="任务历史">
        <Table
          size="small"
          rowKey="id"
          loading={isLoading}
          dataSource={tasks.recent}
          columns={taskColumns}
          pagination={{ pageSize: 10, hideOnSinglePage: true }}
          scroll={{ x: 760 }}
          locale={{ emptyText: '暂无任务' }}
        />
      </Card>
    </Space>
  );
}
