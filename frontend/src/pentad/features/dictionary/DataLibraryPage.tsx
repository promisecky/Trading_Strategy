import {
  Alert,
  App as AntdApp,
  Button,
  Card,
  Checkbox,
  DatePicker,
  Grid,
  Modal,
  Select,
  Space,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import type { Dayjs } from 'dayjs';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { dataLibraryPath, type DataDataset } from '@pentad/app/routes';
import AllWeatherData from '@pentad/features/allweather/AllWeatherPage';
import EtfCategoryPage from '@pentad/features/etfs/EtfCategoryPage';
import EtfList from '@pentad/features/etfs/EtfListPage';
import MacroData from '@pentad/features/macro/MacroPage';
import { runRebuild as runRebuildApi } from '@pentad/features/ops/api';
import { useOpsStatus, useRunOpsTask } from '@pentad/features/ops/useOps';
import Rankings from '@pentad/features/rankings/RankingsPage';

const WATERMARK_META = [
  { key: 'etf_daily', label: 'ETF 日线' },
  { key: 'shares', label: '份额' },
  { key: 'macro', label: '宏观' },
  { key: 'ranking_attack', label: '进攻排名' },
  { key: 'ranking_defense', label: '防御排名' },
  { key: 'allweather', label: '全天候' },
] as const;

const DATASET_ITEMS = [
  { key: 'etfs', label: 'ETF 原始数据', children: <EtfList /> },
  { key: 'etf-categories', label: 'ETF 分类', children: <EtfCategoryPage /> },
  { key: 'macro', label: '宏观事实', children: <MacroData /> },
  { key: 'rankings', label: '每日排名', children: <Rankings /> },
  { key: 'allweather', label: '全天候日度', children: <AllWeatherData /> },
] as const;

/**
 * 数据字典 · 冷库：四个历史事实集合的只读浏览入口。
 * 唯一重建入口在这里；份额回补是 ETF 子页里的独立 T+1 维护动作。
 */
export default function DataLibraryPage({ dataset }: { dataset: DataDataset }) {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const navigate = useNavigate();
  const { message } = AntdApp.useApp();
  const { data: ops } = useOpsStatus();
  const [rebuildOpen, setRebuildOpen] = useState(false);
  const [rebuildStart, setRebuildStart] = useState<Dayjs | null>(null);
  const [rebuildEnd, setRebuildEnd] = useState<Dayjs | null>(null);
  const [resetAllweather, setResetAllweather] = useState(false);
  const [useSeed, setUseSeed] = useState(true);

  const runRebuild = useRunOpsTask<{
    start?: string;
    end?: string;
    reset_allweather?: boolean;
    use_seed?: boolean;
  }>(runRebuildApi);

  const active = ops?.tasks.active;
  const watermarks = ops?.watermarks ?? {};
  const busy = Boolean(active) || runRebuild.isPending;

  const submitRebuild = () => {
    runRebuild.mutate(
      {
        start: rebuildStart?.format('YYYY-MM-DD'),
        end: rebuildEnd?.format('YYYY-MM-DD'),
        reset_allweather: resetAllweather,
        use_seed: useSeed,
      },
      {
        onSuccess: (res) => {
          message.success(`重建任务已提交：${res.task_id}，完成前继续显示已有数据；完成后刷新页面查看。`);
          setRebuildOpen(false);
        },
        onError: (error) => message.error(`重建提交失败：${String(error)}`),
      },
    );
  };

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card
        size="small"
        title="冷库状态 · 重建入口"
        extra={
          <Space wrap size={6}>
            <Tag color="cyan">优先读取已有数据</Tag>
            <Button danger size="small" disabled={busy} onClick={() => setRebuildOpen(true)}>
              全量重建
            </Button>
          </Space>
        }
      >
        <Typography.Paragraph type="secondary" style={{ marginTop: 0, marginBottom: 10, fontSize: 12 }}>
          ETF / 宏观 / 排名 / 全天候日度是可重建的冷库事实。页面优先展示当前 SQLite 中已有的
          预热/历史数据；全量重建在后台执行，完成前部分日期可能尚未更新，但不影响继续浏览。
        </Typography.Paragraph>
        <Space wrap size={[8, 8]}>
          {WATERMARK_META.map((item) => (
            <Tag key={item.key} color={watermarks[item.key] ? 'blue' : 'default'}>
              {item.label} {watermarks[item.key] ?? '—'}
            </Tag>
          ))}
        </Space>
        {active && (
          <Alert
            type="info"
            showIcon
            style={{ marginTop: 10 }}
            message={`当前任务：${active.task}（${active.status}）`}
            description={active.detail ?? active.task_key}
          />
        )}
        {ops?.scheduler?.last_error && (
          <Alert
            type="warning"
            showIcon
            style={{ marginTop: 10 }}
            message={`调度最近错误：${ops.scheduler.last_error}`}
          />
        )}
      </Card>

      {isMobile ? (
        <>
          <Select
            size="large"
            value={dataset}
            onChange={(key) => {
              if (key !== dataset) navigate(dataLibraryPath(key as DataDataset));
            }}
            options={DATASET_ITEMS.map((item) => ({ value: item.key, label: item.label }))}
            style={{ width: '100%' }}
            aria-label="选择数据集"
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            表格列较多时可左右滑动查看完整列。
          </Typography.Text>
          {DATASET_ITEMS.find((item) => item.key === dataset)?.children}
        </>
      ) : (
        <Tabs
          size="small"
          activeKey={dataset}
          onChange={(key) => {
            if (key !== dataset) navigate(dataLibraryPath(key as DataDataset));
          }}
          items={[...DATASET_ITEMS]}
        />
      )}

      <Modal
        title="全量重建冷库"
        open={rebuildOpen}
        onCancel={() => setRebuildOpen(false)}
        onOk={submitRebuild}
        okText="确认重建"
        okButtonProps={{ danger: true, loading: runRebuild.isPending }}
        cancelButtonProps={{ disabled: runRebuild.isPending }}
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            message="长任务，后台执行"
            description="默认先还原 backend/seed 的预热种子，只补种子截止日之后的增量；种子已覆盖最新交易日时无需联网拉全历史。"
          />
          <Space wrap>
            <DatePicker
              allowClear
              placeholder="开始日（默认锚点）"
              value={rebuildStart}
              onChange={setRebuildStart}
            />
            <DatePicker
              allowClear
              placeholder="结束日（默认最近交易日）"
              value={rebuildEnd}
              onChange={setRebuildEnd}
            />
          </Space>
          <Space direction="vertical" size={6}>
            <Checkbox checked={useSeed} onChange={(event) => setUseSeed(event.target.checked)}>
              优先使用种子快照
            </Checkbox>
            <Checkbox
              checked={resetAllweather}
              onChange={(event) => setResetAllweather(event.target.checked)}
            >
              重置全天候区间
            </Checkbox>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            不填日期表示按后端默认锚点到最近交易日；区间重建可用于修复。关闭种子快照后会回退到全量在线拉取。
          </Typography.Text>
        </Space>
      </Modal>
    </Space>
  );
}
