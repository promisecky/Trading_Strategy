import { useState } from 'react';
import { App as AntdApp, Button, Modal, Space, Typography } from 'antd';
import type {
  EtfIndustryExposureRow,
  EtfIndustryInfo,
  EtfIndustryValue,
} from '@pentad/api/types';
import ExposureRowsEditor, { type ExposureRowValue } from '@pentad/features/etfs/ExposureRowsEditor';
import { useSaveIndustryExposures } from '@pentad/features/etfs/useEtfCategories';

interface Props {
  row: EtfIndustryExposureRow;
  industries: EtfIndustryInfo[];
  onClose: () => void;
}

export default function ExposureEditModal({ row, industries, onClose }: Props) {
  const { message } = AntdApp.useApp();
  const save = useSaveIndustryExposures();
  const [exposures, setExposures] = useState<ExposureRowValue[]>(() =>
    row.exposures.map((item) => ({ industry: item.industry, weight: item.weight })),
  );

  const primary = (row.primary_industry ?? null) as EtfIndustryValue | null;
  const total = exposures.reduce((sum, item) => sum + Number(item.weight || 0), 0);
  const primaryWeight = primary
    ? exposures.find((item) => item.industry === primary)?.weight ?? 0
    : 0;
  const maxWeight = Math.max(0, ...exposures.map((item) => Number(item.weight || 0)));
  const valid =
    Boolean(primary) &&
    Math.abs(total - 1) <= 1e-4 &&
    primaryWeight > 0 &&
    primaryWeight + 1e-9 >= maxWeight;

  const handleSave = () => {
    save.mutate(
      {
        code: row.code,
        exposures: exposures.map((item) => ({
          industry: item.industry,
          weight: Number(item.weight),
        })),
      },
      {
        onSuccess: () => {
          message.success(`${row.code} 行业暴露已保存`);
          onClose();
        },
        onError: (err) => message.error(`保存失败：${String(err)}`),
      },
    );
  };

  return (
    <Modal
      title={`编辑行业暴露 · ${row.code} ${row.name}`}
      open
      onCancel={onClose}
      width={640}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={save.isPending} disabled={!valid} onClick={handleSave}>
            保存
          </Button>
        </Space>
      }
    >
      <Space direction="vertical" size={10} style={{ width: '100%' }}>
        <Typography.Text style={{ fontSize: 13, color: 'var(--pentad-text-secondary)' }}>
          主行业：{row.primary_label ?? row.primary_industry ?? '—'}。权重合计 100% 且主行业为最大暴露；
          拆分风险取活跃行业中的最大暴露，达到阈值即命中。
        </Typography.Text>
        <ExposureRowsEditor
          value={exposures}
          industries={industries}
          primaryIndustry={primary}
          onChange={setExposures}
        />
      </Space>
    </Modal>
  );
}
