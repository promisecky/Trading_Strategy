import { Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { CoreFactor } from '@pentad/api/types';
import { fmtNum, fmtPct, returnColor } from '@pentad/shared/format';

function factorValue(factor: CoreFactor) {
  if (factor.value == null) return '—';
  if (factor.kind === 'pct') return fmtPct(factor.value, 1);
  if (factor.kind === 'days') return `${fmtNum(factor.value, 1)} 天`;
  if (factor.kind === 'count') return `${Math.round(factor.value)} 只`;
  return fmtNum(factor.value, 2);
}

/** 进攻/防御排名共用的因子拆解表：字段、对齐、颜色和公式说明保持同一套。 */
export default function FactorDetailTable({
  factors,
  formula,
}: {
  factors: CoreFactor[];
  formula: string;
}) {
  const columns: ColumnsType<CoreFactor> = [
    {
      title: '因子',
      dataIndex: 'label',
      width: 260,
      render: (label: string, factor) => (
        <Space direction="vertical" size={0} style={{ maxWidth: 246 }}>
          <span>{label}</span>
          {factor.note ? (
            <Typography.Text
              type="secondary"
              style={{ fontSize: 10, lineHeight: 1.45, whiteSpace: 'normal' }}
            >
              {factor.note}
            </Typography.Text>
          ) : null}
        </Space>
      ),
    },
    { title: '原始值', width: 100, align: 'right', render: (_, factor) => factorValue(factor) },
    { title: '截面分', width: 90, align: 'right', render: (_, factor) => (factor.z == null ? '—' : fmtNum(factor.z, 2)) },
    {
      title: '权重',
      width: 80,
      align: 'right',
      render: (_, factor) => (factor.weight == null ? '—' : fmtPct(factor.weight, 0)),
    },
    {
      title: '贡献',
      width: 90,
      align: 'right',
      render: (_, factor) => (
        <span style={{ color: returnColor(factor.contrib) }}>{fmtNum(factor.contrib, 4)}</span>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={4} style={{ width: '100%' }}>
      <Table<CoreFactor>
        size="small"
        rowKey="key"
        pagination={false}
        dataSource={factors}
        columns={columns}
        tableLayout="fixed"
        scroll={{ x: 650 }}
        style={{ width: '100%' }}
        locale={{ emptyText: '无因子拆解' }}
      />
      <Typography.Text type="secondary" style={{ fontSize: 11 }}>
        {formula}
      </Typography.Text>
    </Space>
  );
}
