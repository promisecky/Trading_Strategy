import { Card, Space, Tabs, Typography } from 'antd';
import { Link, useNavigate } from 'react-router-dom';
import type { DataDataset, DictionaryTab } from '@pentad/app/routes';
import { DEFAULT_DATA_DATASET, OPS_PATH, PENTAD_BASE, dataLibraryPath } from '@pentad/app/routes';
import CalendarData from '@pentad/features/calendar/CalendarPage';
import DataLibraryPage from '@pentad/features/dictionary/DataLibraryPage';
import ScheduledTasksTab from '@pentad/features/ops/ScheduledTasksTab';

const PAGE_META: Record<DictionaryTab, { description: string }> = {
  calendar: {
    description: '交易日历是独立基础表：只刷新日历，不参与业务数据生成。',
  },
  data: {
    description:
      '数据字典是冷库事实集合：ETF / 宏观 / 排名 / 全天候日度只读浏览；唯一重建入口在本页。',
  },
  schedule: {
    description:
      '六条定时任务的计划时间、下一次执行倒计时、运行进度、动作、写入表和 Python 执行方法。',
  },
};

const PAGE_TITLE: Record<DictionaryTab, string> = {
  calendar: '交易日历',
  data: '数据字典',
  schedule: '定时任务',
};

/** 运维：交易日历、数据字典与定时任务三个入口。 */
export default function DataDictionary({
  tab,
  dataset,
}: {
  tab: DictionaryTab;
  dataset?: DataDataset;
}) {
  const navigate = useNavigate();
  const dataDataset = dataset ?? DEFAULT_DATA_DATASET;

  const items = [
    { key: 'calendar', label: '交易日历', children: <CalendarData /> },
    {
      key: 'data',
      label: '数据字典',
      children: <DataLibraryPage dataset={dataDataset} />,
    },
    {
      key: 'schedule',
      label: '定时任务',
      children: <ScheduledTasksTab />,
    },
  ];

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card size="small" extra={<Link to={OPS_PATH}>数据链路</Link>}>
        <Typography.Text type="secondary">运维</Typography.Text>
        <Typography.Title level={4} style={{ margin: '2px 0 0' }}>
          {PAGE_TITLE[tab]}
        </Typography.Title>
        <Typography.Text type="secondary">{PAGE_META[tab].description}</Typography.Text>
      </Card>
      <Tabs
        activeKey={tab}
        onChange={(key) => {
          if (key === 'data') navigate(dataLibraryPath(dataDataset));
          else navigate(`${PENTAD_BASE}/dictionary/${key}`);
        }}
        items={items}
      />
    </Space>
  );
}
