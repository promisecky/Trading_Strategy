import { useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Empty,
  Grid,
  Input,
  Segmented,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { Link, useLocation } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type {
  EtfCategoryAgentContext,
  EtfCategoryRow,
} from '@pentad/api/types';
import AssociationEditModal from '@pentad/features/etfs/AssociationEditModal';
import CategoryConfigPanel from '@pentad/features/etfs/CategoryConfigPanel';
import IndustryExposurePanel from '@pentad/features/etfs/IndustryExposurePanel';
import ManagementPanel from '@pentad/features/etfs/ManagementPanel';
import { useEtfCategories } from '@pentad/features/etfs/useEtfCategories';

type CategoryTab = 'list' | 'exposures' | 'config' | 'manage';

interface ExposureScope {
  filters: Record<string, unknown>;
  visible_codes: string[];
}

const CATEGORY_TAG_COLOR: Record<string, string> = {
  industry_theme: 'blue',
  broad: 'geekblue',
  style: 'purple',
  cross_border: 'cyan',
  bond: 'gold',
  other: 'default',
};

const categoryTagColor = (category: string | null | undefined) =>
  (category && CATEGORY_TAG_COLOR[category]) || 'default';

const SECONDARY_TEXT = 'var(--pentad-text-secondary)';
const BORDER_COLOR = 'var(--pentad-border)';

export default function EtfCategoryPage() {
  const screens = Grid.useBreakpoint();
  const isMobile = !screens.md;
  const location = useLocation();

  const [categoryFilter, setCategoryFilter] = useState('all');
  const [industryFilter, setIndustryFilter] = useState('all');
  const [boardFilter, setBoardFilter] = useState('all');
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [selectedCodes, setSelectedCodes] = useState<string[]>([]);
  const [activeTab, setActiveTab] = useState<CategoryTab>('list');
  const [editRow, setEditRow] = useState<EtfCategoryRow | null>(null);
  const [exposureScope, setExposureScope] = useState<ExposureScope>({
    filters: { category: 'industry_theme' },
    visible_codes: [],
  });

  const { data, isLoading, error } = useEtfCategories({
    category:
      categoryFilter === 'all' || categoryFilter === 'unclassified'
        ? undefined
        : categoryFilter,
    industry: industryFilter === 'all' ? undefined : industryFilter,
    board: boardFilter === 'all' ? undefined : boardFilter,
    unclassified: categoryFilter === 'unclassified' ? true : undefined,
    q: keyword.trim() || undefined,
    page,
    page_size: pageSize,
  });

  const summary = data?.summary;
  const categories = useMemo(() => data?.categories ?? [], [data]);
  const industries = useMemo(() => data?.industries ?? [], [data]);
  const boards = useMemo(() => data?.boards ?? [], [data]);
  const rows = useMemo(() => data?.rows ?? [], [data]);
  const total = data?.total ?? 0;

  const categoryByValue = useMemo(
    () => new Map(categories.map((item) => [item.value, item])),
    [categories],
  );
  const activeCategory = categoryByValue.get(categoryFilter);
  const showIndustryFilter =
    categoryFilter === 'all'
      ? categories.some((item) => item.allow_industry)
      : Boolean(activeCategory?.allow_industry);
  const showBoardFilter =
    categoryFilter === 'all'
      ? categories.some((item) => item.allow_board)
      : Boolean(activeCategory?.allow_board);

  const categoryOptions = useMemo(
    () => categories.map((item) => ({ value: item.value, label: item.label })),
    [categories],
  );
  const industryOptions = useMemo(
    () => industries.map((item) => ({ value: item.value, label: item.label })),
    [industries],
  );
  const boardOptions = useMemo(
    () => boards.map((item) => ({ value: item.value, label: item.label })),
    [boards],
  );
  const labelOf = (value: string | null | undefined) =>
    categories.find((item) => item.value === value)?.label ?? value ?? '—';
  const boardDescriptionOf = (value: string | null | undefined) =>
    boards.find((item) => item.value === value)?.description ?? null;

  const activeCount = summary?.active ?? 0;
  const activeClassified = summary?.active_classified ?? 0;
  const activeUnclassified = summary?.active_unclassified ?? 0;

  const summaryItems: Array<{
    label: string;
    value: number;
    accent?: boolean;
    warning?: boolean;
  }> = [
    { label: '全部', value: summary?.total ?? 0 },
    { label: '在册', value: activeCount },
    { label: '在册已分类', value: activeClassified },
    {
      label: '在册未分类',
      value: activeUnclassified,
      warning: activeUnclassified > 0,
    },
    ...categories.map((item) => ({
      label: item.label,
      value: summary?.category_counts?.[item.value] ?? 0,
      accent: item.value === 'industry_theme',
    })),
  ];

  const listFilters = useMemo(() => {
    const filters: Record<string, unknown> = {};
    if (categoryFilter === 'unclassified') filters.unclassified = true;
    else if (categoryFilter !== 'all') filters.category = categoryFilter;
    if (industryFilter !== 'all') filters.industry = industryFilter;
    if (boardFilter !== 'all') filters.board = boardFilter;
    if (keyword.trim()) filters.q = keyword.trim();
    return filters;
  }, [boardFilter, categoryFilter, industryFilter, keyword]);

  const selectUnclassified = () => {
    setCategoryFilter('unclassified');
    setIndustryFilter('all');
    setBoardFilter('all');
    setPage(1);
    setSelectedCodes([]);
  };

  const agentContext: EtfCategoryAgentContext = useMemo(() => {
    if (activeTab === 'exposures') {
      return {
        active_tab: 'exposures',
        filters: exposureScope.filters,
        visible_codes: exposureScope.visible_codes,
        selected_codes: [],
      };
    }
    return {
      active_tab: activeTab,
      filters: listFilters,
      visible_codes: rows.map((row) => row.code),
      selected_codes: selectedCodes,
    };
  }, [activeTab, exposureScope, listFilters, rows, selectedCodes]);

  const columns: ColumnsType<EtfCategoryRow> = [
    {
      title: '代码',
      dataIndex: 'code',
      width: 88,
      fixed: 'left',
      render: (code: string) => (
        <Link
          to={etfDetailPath(code)}
          state={{ from: location.pathname + location.search }}
          onClick={(event) => event.stopPropagation()}
          style={{ fontVariantNumeric: 'tabular-nums' }}
        >
          {code}
        </Link>
      ),
    },
    {
      title: '名称',
      dataIndex: 'name',
      width: 290,
      render: (name: string, row) => (
        <Space direction="vertical" size={1}>
          <Typography.Text strong ellipsis={{ tooltip: name }} style={{ maxWidth: 272 }}>
            {name}
          </Typography.Text>
          <Typography.Text style={{ fontSize: 11, color: SECONDARY_TEXT }}>
            {row.fund_type ?? '类型未知'}
            {row.list_date ? ` · 上市 ${row.list_date}` : ''}
          </Typography.Text>
          {row.status === 'delisted' && (
            <Typography.Text style={{ fontSize: 11, color: 'var(--pentad-up)' }}>
              已退市
            </Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: '分类',
      key: 'category',
      width: 112,
      render: (_, row) =>
        row.category ? (
          <Tag color={categoryTagColor(row.category)} style={{ marginInlineEnd: 0 }}>
            {row.category_label ?? labelOf(row.category)}
          </Tag>
        ) : (
          <Tag color="warning" style={{ marginInlineEnd: 0 }}>
            未分类
          </Tag>
        ),
    },
    {
      title: '主行业 / 行业暴露',
      key: 'industry',
      width: 220,
      render: (_, row) => {
        if (row.category !== 'industry_theme') {
          return <Typography.Text type="secondary">—</Typography.Text>;
        }
        if (!row.industry && row.exposures.length === 0) {
          return <Typography.Text type="secondary">—</Typography.Text>;
        }
        const exposureText = row.exposures
          .map((item) => `${item.label} ${Math.round(item.weight * 100)}%`)
          .join(' · ');
        return (
          <Space direction="vertical" size={1}>
            <Typography.Text>{row.industry_label ?? row.industry}</Typography.Text>
            {row.exposures.length > 1 && (
              <Typography.Text
                ellipsis={{ tooltip: exposureText }}
                style={{ fontSize: 11, color: SECONDARY_TEXT, maxWidth: 200 }}
              >
                {exposureText}
              </Typography.Text>
            )}
          </Space>
        );
      },
    },
    {
      title: (
        <Tooltip title="科创/创业/双创小宽基命中关联行业拆分时用于联动降权（0.20）；行业主题/风格/其他 ETF 的板块仅作归属展示，不参与联动扣分；沪深300/中证500 等大宽基不填板块。">
          <span style={{ borderBottom: `1px dashed ${BORDER_COLOR}`, cursor: 'help' }}>板块</span>
        </Tooltip>
      ),
      key: 'board',
      width: 140,
      render: (_, row) => {
        if (!row.board) {
          return <Typography.Text type="secondary">—</Typography.Text>;
        }
        const description = boardDescriptionOf(row.board);
        const hint =
          row.category === 'broad'
            ? `小宽基联动 · ${description ?? '关联行业拆分时扣 0.20'}`
            : `板块归属 · ${description ?? '仅用于分类与检索'}（不参与联动扣分）`;
        return (
          <Tooltip title={hint}>
            <Tag
              color={row.category === 'broad' ? 'geekblue' : 'default'}
              style={{ marginInlineEnd: 0, cursor: 'help' }}
            >
              {row.board_label ?? row.board}
            </Tag>
          </Tooltip>
        );
      },
    },
    {
      title: '操作',
      key: 'action',
      width: 92,
      fixed: 'right',
      render: (_, row) => (
        <Button
          type="link"
          size="small"
          style={{ padding: 0 }}
          onClick={() => setEditRow(row)}
        >
          {row.category ? '编辑' : '设置分类'}
        </Button>
      ),
    },
  ];

  if (error) {
    return <Alert type="error" showIcon message="ETF 分类加载失败" description={String(error)} />;
  }

  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Card
        size="small"
        title="ETF 分类与配置"
        extra={
          <Space size={8} wrap>
            <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
              当前结果 {total} 只
            </Typography.Text>
            <Tag
              color={activeUnclassified > 0 ? 'warning' : 'success'}
              style={{ marginInlineEnd: 0 }}
            >
              {activeUnclassified > 0
                ? `在册未分类 ${activeUnclassified} 只`
                : `在册已全部分类 ${activeClassified}/${activeCount}`}
            </Tag>
          </Space>
        }
      >
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Segmented
            block
            value={activeTab}
            onChange={(value) => setActiveTab(value as CategoryTab)}
            options={[
              { label: isMobile ? '清单' : '分类清单', value: 'list' },
              { label: isMobile ? '暴露' : '行业暴露', value: 'exposures' },
              { label: isMobile ? '规则' : '规则与配置', value: 'config' },
              { label: isMobile ? '管理' : '管理与 Agent', value: 'manage' },
            ]}
          />

          {activeTab === 'list' && (
            <>
              {activeUnclassified > 0 && (
                <Alert
                  type="warning"
                  showIcon
                  message={`有 ${activeUnclassified} 只在册 ETF 尚未分类`}
                  description="每日 00:20 的自动分类任务会在 ETF 清单刷新成功后分析新增标的；也可以现在筛选并手动设置分类。"
                  action={
                    <Button
                      size="small"
                      disabled={categoryFilter === 'unclassified'}
                      onClick={selectUnclassified}
                    >
                      {categoryFilter === 'unclassified' ? '已筛选' : '只看未分类'}
                    </Button>
                  }
                />
              )}
              <div
                style={{
                  paddingBottom: 10,
                  borderBottom: `1px solid ${BORDER_COLOR}`,
                }}
              >
                <div
                  style={{
                    display: 'flex',
                    flexWrap: 'wrap',
                    alignItems: 'baseline',
                    gap: '6px 18px',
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
                          color: item.warning
                            ? 'var(--pentad-amber)'
                            : item.accent
                              ? 'var(--pentad-blue)'
                              : undefined,
                        }}
                      >
                        {item.value}
                      </Typography.Text>
                    </span>
                  ))}
                </div>
                <Typography.Text
                  style={{ display: 'block', marginTop: 4, fontSize: 11, color: SECONDARY_TEXT }}
                >
                  判定口径：etf_category 中存在非空 category 记录即已分类；在册未分类由每日 00:20
                  自动分类任务处理。
                </Typography.Text>
              </div>

              <div
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  gap: 8,
                }}
              >
                <Select
                  style={{ width: isMobile ? 'calc(50% - 4px)' : 140 }}
                  value={categoryFilter}
                  onChange={(value) => {
                    setCategoryFilter(value);
                    setIndustryFilter('all');
                    setBoardFilter('all');
                    setPage(1);
                    setSelectedCodes([]);
                  }}
                  options={[
                    { value: 'all', label: '全部分类' },
                    { value: 'unclassified', label: `在册未分类（${activeUnclassified}）` },
                    ...categoryOptions,
                  ]}
                />
                {showIndustryFilter && (
                  <Select
                    style={{ width: isMobile ? 'calc(50% - 4px)' : 156 }}
                    value={industryFilter}
                    onChange={(value) => {
                      setIndustryFilter(value);
                      setPage(1);
                      setSelectedCodes([]);
                    }}
                    options={[
                      { value: 'all', label: '全部主行业' },
                      ...industryOptions,
                    ]}
                  />
                )}
                {showBoardFilter && (
                  <Select
                    style={{ width: isMobile ? 'calc(50% - 4px)' : 156 }}
                    value={boardFilter}
                    onChange={(value) => {
                      setBoardFilter(value);
                      setPage(1);
                      setSelectedCodes([]);
                    }}
                    options={[
                      { value: 'all', label: '全部板块' },
                      ...boardOptions,
                    ]}
                  />
                )}
                <Input.Search
                  allowClear
                  placeholder="搜索代码或名称"
                  style={{ width: isMobile ? '100%' : 220 }}
                  onSearch={(value) => {
                    setKeyword(value);
                    setPage(1);
                    setSelectedCodes([]);
                  }}
                  onChange={(event) => {
                    setKeyword(event.target.value);
                    setPage(1);
                    setSelectedCodes([]);
                  }}
                />
                {selectedCodes.length > 0 && (
                  <Space size={6} style={{ marginLeft: isMobile ? 0 : 'auto' }}>
                    <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
                      已选 {selectedCodes.length} 只（可传给 Agent）
                    </Typography.Text>
                    <Button type="link" size="small" style={{ padding: 0 }} onClick={() => setSelectedCodes([])}>
                      清空
                    </Button>
                  </Space>
                )}
              </div>

              <Table<EtfCategoryRow>
                size="small"
                rowKey="code"
                loading={isLoading}
                columns={columns}
                dataSource={rows}
                rowClassName={(row) => (row.category ? '' : 'etf-category-unclassified-row')}
                rowSelection={{
                  selectedRowKeys: selectedCodes,
                  onChange: (keys) => setSelectedCodes(keys.map((key) => String(key))),
                }}
                pagination={{
                  current: page,
                  pageSize,
                  total,
                  showSizeChanger: true,
                  pageSizeOptions: ['20', '50', '100', '200'],
                  onChange: (nextPage, nextSize) => {
                    setPage(nextSize === pageSize ? nextPage : 1);
                    setPageSize(nextSize);
                    setSelectedCodes([]);
                  },
                }}
                scroll={{ x: 1040 }}
                locale={{
                  emptyText: (
                    <Empty
                      description={
                        categoryFilter === 'unclassified' ? '在册 ETF 已全部分类' : '无匹配标的'
                      }
                    />
                  ),
                }}
              />
            </>
          )}

          {activeTab === 'exposures' &&
            (data ? (
              <IndustryExposurePanel
                industries={industries}
                threshold={data.config.rules.split_exposure_threshold}
                onScopeChange={setExposureScope}
              />
            ) : (
              <div style={{ padding: 24, textAlign: 'center' }}>
                <Spin />
              </div>
            ))}

          {activeTab === 'config' &&
            (data ? (
              <CategoryConfigPanel data={data} />
            ) : (
              <div style={{ padding: 24, textAlign: 'center' }}>
                <Spin />
              </div>
            ))}

          {activeTab === 'manage' &&
            (data ? (
              <ManagementPanel data={data} context={agentContext} />
            ) : (
              <div style={{ padding: 24, textAlign: 'center' }}>
                <Spin />
              </div>
            ))}
        </Space>
      </Card>

      <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT, paddingInline: 2 }}>
        下拉元数据与分类关联支持页面在线维护；行业主题按多行业暴露（最大暴露 ≥30% 命中）扣 0.20；
        科创/创业/双创小宽基联动扣 0.20；沪深/中证等大宽基不参与；改动会写入待修复变化，需重建后生效。
        完整知识与参数见「规则与配置」。
      </Typography.Text>

      {editRow && (
        <AssociationEditModal
          row={editRow}
          categories={categories}
          industries={industries}
          boards={boards}
          onClose={() => setEditRow(null)}
        />
      )}
    </Space>
  );
}
