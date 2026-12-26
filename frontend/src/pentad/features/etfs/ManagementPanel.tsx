import { useState } from 'react';
import { Segmented, Space, Typography } from 'antd';
import type { EtfCategoriesResponse, EtfCategoryAgentContext } from '@pentad/api/types';
import AgentPanel from '@pentad/features/etfs/AgentPanel';
import MetadataManagementPanel from '@pentad/features/etfs/MetadataManagementPanel';

type ManagementTab = 'metadata' | 'agent';

const SECONDARY_TEXT = 'var(--pentad-text-secondary)';

interface Props {
  data: EtfCategoriesResponse;
  context: EtfCategoryAgentContext;
}

export default function ManagementPanel({ data, context }: Props) {
  const [tab, setTab] = useState<ManagementTab>('metadata');
  return (
    <Space direction="vertical" size={14} style={{ width: '100%' }}>
      <Segmented<ManagementTab>
        block
        value={tab}
        onChange={setTab}
        options={[
          { label: '元数据管理', value: 'metadata' },
          { label: 'Agent 分析', value: 'agent' },
        ]}
      />
      {tab === 'metadata' ? (
        <MetadataManagementPanel data={data} />
      ) : (
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
            手动触发：页面筛选参数与范围 ETF 会随请求传给 Agent；Agent 返回的分析与建议变更先预览，
            勾选确认后由后端同一校验入口写入数据库。
          </Typography.Text>
          <AgentPanel data={data} context={context} />
        </Space>
      )}
    </Space>
  );
}
