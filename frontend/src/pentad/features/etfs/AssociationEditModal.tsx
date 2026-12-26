import { useMemo, useState } from 'react';
import { App as AntdApp, Button, Modal, Popconfirm, Select, Space, Typography } from 'antd';
import type {
  EtfBoardInfo,
  EtfBoardValue,
  EtfCategoryInfo,
  EtfCategoryRow,
  EtfCategoryValue,
  EtfIndustryInfo,
  EtfIndustryValue,
} from '@pentad/api/types';
import ExposureRowsEditor, { type ExposureRowValue } from '@pentad/features/etfs/ExposureRowsEditor';
import {
  useDeleteCategoryAssociation,
  useSaveCategoryAssociation,
} from '@pentad/features/etfs/useEtfCategories';

interface Props {
  row: EtfCategoryRow;
  categories: EtfCategoryInfo[];
  industries: EtfIndustryInfo[];
  boards: EtfBoardInfo[];
  onClose: () => void;
}

export default function AssociationEditModal({
  row,
  categories,
  industries,
  boards,
  onClose,
}: Props) {
  const { message } = AntdApp.useApp();
  const save = useSaveCategoryAssociation();
  const remove = useDeleteCategoryAssociation();
  const [category, setCategory] = useState<EtfCategoryValue | undefined>(row.category ?? undefined);
  const [industry, setIndustry] = useState<EtfIndustryValue | null>(row.industry ?? null);
  const [board, setBoard] = useState<EtfBoardValue | null>(row.board ?? null);
  const [exposures, setExposures] = useState<ExposureRowValue[]>(() =>
    (row.exposures ?? []).map((item) => ({
      industry: item.industry,
      weight: item.weight,
    })),
  );

  const categoryInfo = useMemo(
    () => categories.find((item) => item.value === category),
    [categories, category],
  );
  const total = exposures.reduce((sum, item) => sum + Number(item.weight || 0), 0);
  const primaryWeight = industry
    ? exposures.find((item) => item.industry === industry)?.weight ?? 0
    : 0;
  const maxWeight = Math.max(0, ...exposures.map((item) => Number(item.weight || 0)));
  const exposuresOk =
    category !== 'industry_theme' ||
    (Math.abs(total - 1) <= 1e-4 &&
      Boolean(industry) &&
      primaryWeight > 0 &&
      primaryWeight + 1e-9 >= maxWeight);
  const canSave =
    Boolean(category) &&
    Boolean(!categoryInfo?.allow_industry || industry) &&
    exposuresOk;

  const handleCategoryChange = (value: EtfCategoryValue) => {
    setCategory(value);
    const info = categories.find((item) => item.value === value);
    if (!info?.allow_industry) {
      setIndustry(null);
    } else if (!industry) {
      const first = industries[0]?.value ?? null;
      setIndustry(first);
      if (value === 'industry_theme' && first) {
        setExposures([{ industry: first, weight: 1 }]);
      }
    } else if (value === 'industry_theme' && exposures.length === 0) {
      setExposures([{ industry, weight: 1 }]);
    }
    if (!info?.allow_board) setBoard(null);
  };

  const handleIndustryChange = (value: EtfIndustryValue) => {
    const previous = industry;
    setIndustry(value);
    if (category !== 'industry_theme') return;
    setExposures((prev) => {
      if (prev.length === 0) return [{ industry: value, weight: 1 }];
      if (prev.some((item) => item.industry === value)) return prev;
      if (previous) {
        const index = prev.findIndex((item) => item.industry === previous);
        if (index >= 0) {
          return prev.map((item, i) => (i === index ? { ...item, industry: value } : item));
        }
      }
      return [...prev, { industry: value, weight: 0 }];
    });
  };

  const handleSave = () => {
    if (!category) return;
    const info = categories.find((item) => item.value === category);
    save.mutate(
      {
        code: row.code,
        category,
        industry: info?.allow_industry ? industry : null,
        board: info?.allow_board ? board : null,
        ...(category === 'industry_theme'
          ? {
              exposures: exposures.map((item) => ({
                industry: item.industry,
                weight: Number(item.weight),
              })),
            }
          : {}),
      },
      {
        onSuccess: () => {
          message.success(`${row.code} 分类关联已保存`);
          onClose();
        },
        onError: (err) => message.error(`保存失败：${String(err)}`),
      },
    );
  };

  const handleDelete = () => {
    remove.mutate(row.code, {
      onSuccess: () => {
        message.success(`${row.code} 分类关联已移除`);
        onClose();
      },
      onError: (err) => message.error(`移除失败：${String(err)}`),
    });
  };

  const options = industries.map((item) => ({ value: item.value, label: item.label }));

  return (
    <Modal
      title={`编辑分类关联 · ${row.code} ${row.name}`}
      open
      onCancel={onClose}
      width={720}
      footer={
        <Space>
          {row.category && (
            <Popconfirm
              title="移除该 ETF 的分类与暴露关联？"
              description="移除后该标的变为未分类，不再进入行业主题池与拆分风险。"
              onConfirm={handleDelete}
            >
              <Button danger loading={remove.isPending}>
                移除关联
              </Button>
            </Popconfirm>
          )}
          <Button onClick={onClose}>取消</Button>
          <Button
            type="primary"
            loading={save.isPending}
            disabled={!canSave}
            onClick={handleSave}
          >
            保存
          </Button>
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        <Space size={12} wrap>
          <span style={{ width: 82, color: 'var(--pentad-text-secondary)' }}>分类</span>
          <Select<EtfCategoryValue>
            style={{ width: 240 }}
            value={category}
            placeholder="选择分类"
            options={categories.map((item) => ({ value: item.value, label: item.label }))}
            onChange={handleCategoryChange}
          />
        </Space>
        {categoryInfo?.allow_industry && (
          <Space size={12} wrap>
            <span style={{ width: 82, color: 'var(--pentad-text-secondary)' }}>主行业</span>
            <Select<EtfIndustryValue>
              style={{ width: 240 }}
              value={industry ?? undefined}
              placeholder="选择主行业"
              options={options}
              onChange={handleIndustryChange}
            />
          </Space>
        )}
        {categoryInfo?.allow_board && (
          <Space size={12} wrap>
            <span style={{ width: 82, color: 'var(--pentad-text-secondary)' }}>板块</span>
            <Select<EtfBoardValue>
              style={{ width: 240 }}
              allowClear
              value={board ?? undefined}
              placeholder="不设置"
              options={boards.map((item) => ({ value: item.value, label: item.label }))}
              onChange={(value) => setBoard(value ?? null)}
            />
            <Typography.Text style={{ fontSize: 12, color: 'var(--pentad-text-secondary)' }}>
              仅科创/创业/双创小宽基参与拆分联动；行业主题/风格/其他仅展示
            </Typography.Text>
          </Space>
        )}
        {category === 'industry_theme' && (
          <div>
            <Typography.Text
              style={{ display: 'block', marginBottom: 6, color: 'var(--pentad-text-secondary)' }}
            >
              行业暴露（展示与拆分风险半径；权重合计 100%，主行业必须存在且最大）
            </Typography.Text>
            <ExposureRowsEditor
              value={exposures}
              industries={industries}
              primaryIndustry={industry}
              onChange={setExposures}
            />
          </div>
        )}
      </Space>
    </Modal>
  );
}
