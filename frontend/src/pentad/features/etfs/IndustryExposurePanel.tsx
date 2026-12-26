import { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Empty,
  Input,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { Link } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type {
  EtfIndustryExposureRow,
  EtfIndustryInfo,
  EtfIndustryValue,
} from '@pentad/api/types';
import { useIndustryExposures } from '@pentad/features/etfs/useEtfCategories';
import ExposureEditModal from '@pentad/features/etfs/ExposureEditModal';

const SECONDARY_TEXT = 'var(--pentad-text-secondary)';
const BORDER_COLOR = 'var(--pentad-border)';

interface Props {
  industries: EtfIndustryInfo[];
  threshold: number;
  onScopeChange?: (scope: {
    filters: Record<string, unknown>;
    visible_codes: string[];
  }) => void;
}

export default function IndustryExposurePanel({
  industries,
  threshold,
  onScopeChange,
}: Props) {
  const [keyword, setKeyword] = useState('');
  const [industryFilter, setIndustryFilter] = useState<'all' | EtfIndustryValue>('all');
  const [multiOnly, setMultiOnly] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [editRow, setEditRow] = useState<EtfIndustryExposureRow | null>(null);

  const { data, isLoading, error } = useIndustryExposures({
    q: keyword.trim() || undefined,
    industry: industryFilter === 'all' ? undefined : industryFilter,
    multi_only: multiOnly,
    page,
    page_size: pageSize,
  });

  const industryOptions = useMemo(
    () => industries.map((item) => ({ value: item.value, label: item.label })),
    [industries],
  );
  const summary = data?.summary;
  const rows = useMemo(() => data?.rows ?? [], [data]);
  const total = data?.total ?? 0;
  const thresholdPct = Math.round(threshold * 100);

  useEffect(() => {
    onScopeChange?.({
      filters: {
        category: 'industry_theme',
        exposure_q: keyword.trim() || undefined,
        exposure_industry: industryFilter === 'all' ? undefined : industryFilter,
        exposure_multi_only: multiOnly ? true : undefined,
      },
      visible_codes: rows.map((row) => row.code),
    });
  }, [industryFilter, keyword, multiOnly, onScopeChange, rows]);

  const summaryItems = [
    { label: '行业主题 ETF', value: summary?.total ?? 0 },
    { label: '多行业暴露', value: summary?.multi ?? 0, accent: true },
    { label: '单行业', value: summary?.single ?? 0 },
    { label: '暴露记录', value: summary?.exposure_rows ?? 0 },
    { label: '覆盖行业', value: summary?.industries_covered ?? 0 },
  ];

  const columns: ColumnsType<EtfIndustryExposureRow> = [
    {
      title: '代码',
      dataIndex: 'code',
      width: 88,
      render: (code: string) => (
        <Link to={etfDetailPath(code)} style={{ fontVariantNumeric: 'tabular-nums' }}>
          {code}
        </Link>
      ),
    },
    {
      title: '名称',
      dataIndex: 'name',
      width: 250,
      render: (name: string, row) => (
        <Space direction="vertical" size={1}>
          <Typography.Text strong ellipsis={{ tooltip: name }} style={{ maxWidth: 232 }}>
            {name}
          </Typography.Text>
          <Typography.Text style={{ fontSize: 11, color: SECONDARY_TEXT }}>
            {row.fund_type ?? '类型未知'}
            {row.status === 'delisted' ? ' · 已退市' : ''}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '主行业',
      key: 'primary',
      width: 132,
      render: (_, row) => row.primary_label ?? row.primary_industry ?? '—',
    },
    {
      title: (
        <Tooltip title="按暴露权重从高到低；主行业为蓝色，其余达到阈值的高亮。拆分风险窗口内取活跃行业最大暴露，达到阈值即命中并固定扣 0.20，多行业只扣一次。">
          <span style={{ borderBottom: `1px dashed ${BORDER_COLOR}`, cursor: 'help' }}>
            行业暴露（权重合计 100%）
          </span>
        </Tooltip>
      ),
      key: 'exposures',
      render: (_, row) => (
        <Space size={[4, 4]} wrap>
          {row.exposures.map((item) => (
            <Tag
              key={item.industry}
              color={
                item.is_primary
                  ? 'blue'
                  : item.weight + 1e-9 >= threshold
                    ? 'geekblue'
                    : 'default'
              }
              style={{ marginInlineEnd: 0, fontVariantNumeric: 'tabular-nums' }}
            >
              {item.label} {Math.round(item.weight * 100)}%
            </Tag>
          ))}
        </Space>
      ),
    },
    {
      title: '操作',
      key: 'action',
      width: 70,
      render: (_, row) => (
        <Button type="link" size="small" style={{ padding: 0 }} onClick={() => setEditRow(row)}>
          编辑
        </Button>
      ),
    },
  ];

  if (error) {
    return <Alert type="error" showIcon message="行业暴露加载失败" description={String(error)} />;
  }

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          alignItems: 'baseline',
          gap: '6px 18px',
          paddingBottom: 10,
          borderBottom: `1px solid ${BORDER_COLOR}`,
        }}
      >
        {summaryItems.map((item) => (
          <span key={item.label} style={{ display: 'inline-flex', alignItems: 'baseline', gap: 5 }}>
            <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
              {item.label}
            </Typography.Text>
            <Typography.Text
              strong
              style={{
                fontSize: 15,
                fontVariantNumeric: 'tabular-nums',
                color: item.accent ? 'var(--pentad-blue)' : undefined,
              }}
            >
              {item.value}
            </Typography.Text>
          </span>
        ))}
        <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT, marginLeft: 'auto' }}>
          命中阈值 {thresholdPct}% · 扣 0.20 · 只扣一次
        </Typography.Text>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
        <Input.Search
          allowClear
          placeholder="搜索代码或名称"
          style={{ width: 220 }}
          onSearch={(value) => {
            setKeyword(value);
            setPage(1);
          }}
          onChange={(event) => {
            setKeyword(event.target.value);
            setPage(1);
          }}
        />
        <Select
          style={{ width: 168 }}
          value={industryFilter}
          onChange={(value) => {
            setIndustryFilter(value);
            setPage(1);
          }}
          options={[
            { value: 'all', label: '包含全部行业' },
            ...industryOptions,
          ]}
        />
        <Space size={6}>
          <Switch
            size="small"
            checked={multiOnly}
            onChange={(checked) => {
              setMultiOnly(checked);
              setPage(1);
            }}
          />
          <Typography.Text style={{ fontSize: 13 }}>仅多行业</Typography.Text>
        </Space>
        <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT, marginLeft: 'auto' }}>
          共 {total} 只
        </Typography.Text>
      </div>

      <Table<EtfIndustryExposureRow>
        size="small"
        rowKey="code"
        loading={isLoading}
        columns={columns}
        dataSource={rows}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          pageSizeOptions: ['20', '50', '100', '200'],
          onChange: (nextPage, nextSize) => {
            setPage(nextSize === pageSize ? nextPage : 1);
            setPageSize(nextSize);
          },
        }}
        scroll={{ x: 960 }}
        locale={{ emptyText: <Empty description="无匹配行业暴露" /> }}
      />
      {editRow && (
        <ExposureEditModal
          row={editRow}
          industries={industries}
          onClose={() => setEditRow(null)}
        />
      )}
    </Space>
  );
}
