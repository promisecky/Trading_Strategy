import { Button, InputNumber, Select, Space, Typography } from 'antd';
import type { EtfIndustryInfo, EtfIndustryValue } from '@pentad/api/types';

export interface ExposureRowValue {
  industry: EtfIndustryValue;
  weight: number;
}

interface Props {
  value: ExposureRowValue[];
  industries: EtfIndustryInfo[];
  primaryIndustry?: EtfIndustryValue | null;
  onChange: (next: ExposureRowValue[]) => void;
}

export default function ExposureRowsEditor({
  value,
  industries,
  primaryIndustry,
  onChange,
}: Props) {
  const total = value.reduce((sum, item) => sum + (Number(item.weight) || 0), 0);
  const totalPct = Math.round(total * 10000) / 100;
  const primaryWeight = primaryIndustry
    ? value.find((item) => item.industry === primaryIndustry)?.weight ?? 0
    : 0;
  const maxWeight = Math.max(0, ...value.map((item) => Number(item.weight) || 0));
  const primaryOk = !primaryIndustry || (primaryWeight > 0 && primaryWeight + 1e-9 >= maxWeight);
  const sumOk = Math.abs(total - 1) <= 1e-4;

  const updateRow = (index: number, patch: Partial<ExposureRowValue>) => {
    onChange(value.map((item, i) => (i === index ? { ...item, ...patch } : item)));
  };

  const addRow = () => {
    const used = new Set(value.map((item) => item.industry));
    const next = industries.find((item) => !used.has(item.value));
    if (!next) return;
    onChange([...value, { industry: next.value, weight: 0 }]);
  };

  return (
    <Space direction="vertical" size={8} style={{ width: '100%' }}>
      {value.map((item, index) => {
        const others = new Set(
          value.filter((_, i) => i !== index).map((other) => other.industry),
        );
        return (
          <div
            key={`${item.industry}-${index}`}
            style={{
              display: 'grid',
              gridTemplateColumns: 'minmax(0, 1fr) 92px auto',
              gap: 6,
              alignItems: 'center',
              width: '100%',
            }}
          >
            <Select<EtfIndustryValue>
              style={{ width: '100%' }}
              value={item.industry}
              options={industries
                .filter((option) => option.value === item.industry || !others.has(option.value))
                .map((option) => ({ value: option.value, label: option.label }))}
              onChange={(industry) => updateRow(index, { industry })}
            />
            <InputNumber
              style={{ width: '100%' }}
              min={0}
              max={100}
              step={1}
              formatter={(display) =>
                display === undefined || display === null ? '' : `${display}%`
              }
              parser={(display) => Number((display ?? '').replace('%', ''))}
              value={Math.round((Number(item.weight) || 0) * 10000) / 100}
              onChange={(percent) => updateRow(index, { weight: (Number(percent) || 0) / 100 })}
            />
            <Button
              type="text"
              danger
              size="small"
              disabled={value.length <= 1}
              onClick={() => onChange(value.filter((_, i) => i !== index))}
            >
              删除
            </Button>
          </div>
        );
      })}
      <Space size={10} wrap>
        <Button size="small" onClick={addRow} disabled={value.length >= industries.length}>
          添加行业
        </Button>
        <Typography.Text
          style={{
            fontSize: 12,
            color: sumOk ? 'var(--pentad-text-secondary)' : 'var(--pentad-up)',
          }}
        >
          合计 {totalPct}%
          {sumOk ? '' : '（必须为 100%）'}
        </Typography.Text>
        {primaryIndustry && (
          <Typography.Text
            style={{
              fontSize: 12,
              color: primaryOk ? 'var(--pentad-text-secondary)' : 'var(--pentad-up)',
            }}
          >
            主行业权重需存在且为最大
          </Typography.Text>
        )}
      </Space>
    </Space>
  );
}
