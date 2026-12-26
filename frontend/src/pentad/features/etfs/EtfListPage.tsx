import { useEffect, useState } from 'react';
import { Alert, Card, Col, Empty, Input, Row, Segmented, Space, Statistic, Table, Tag, Typography } from 'antd';
import type { TableProps } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useLocation, useNavigate } from 'react-router-dom';
import { etfDetailPath } from '@pentad/app/routes';
import type { EtfCoverage, EtfCoverageQuery } from '@pentad/api/types';
import EtfMaintenanceCard from '@pentad/features/etfs/EtfMaintenanceCard';
import { useEtfCoverage } from '@pentad/features/etfs/useEtfs';

type StatusFilter = NonNullable<EtfCoverageQuery['status']>;
type SortBy = NonNullable<EtfCoverageQuery['sort_by']>;
type SortOrder = NonNullable<EtfCoverageQuery['sort_order']>;

const STATUS_OPTIONS = [
  { label: '全部', value: 'all' },
  { label: '有K线', value: 'daily' },
  { label: '缺K线', value: 'noDaily' },
  { label: '缺份额', value: 'noShares' },
  { label: '退市', value: 'delisted' },
];

function sortOrderOf(active: boolean, order: SortOrder): 'ascend' | 'descend' | null {
  if (!active) return null;
  return order === 'asc' ? 'ascend' : 'descend';
}

function buildColumns(sortBy: SortBy, sortOrder: SortOrder): ColumnsType<EtfCoverage> {
  return [
    { title: '代码', dataIndex: 'code', width: 100, fixed: 'left' },
    {
      title: '名称',
      dataIndex: 'name',
      width: 200,
      ellipsis: true,
      render: (name: string) => <Typography.Text strong>{name}</Typography.Text>,
    },
    {
      title: '类型',
      dataIndex: 'fund_type',
      width: 130,
      render: (type: string | null) => (type ? <Tag>{type}</Tag> : <Tag color="default">未知</Tag>),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (status: EtfCoverage['status'], r) =>
        status === 'delisted' ? (
          <Tag color="red" title={r.delisted_at ?? undefined}>
            退市
          </Tag>
        ) : (
          <Tag color="green">在册</Tag>
        ),
    },
    {
      title: 'K线区间',
      key: 'daily_last',
      width: 200,
      sorter: true,
      sortOrder: sortOrderOf(sortBy === 'daily_last', sortOrder),
      render: (_, r) =>
        r.daily_first ? `${r.daily_first} ~ ${r.daily_last}` : <Typography.Text type="secondary">无数据</Typography.Text>,
    },
    {
      title: 'K线行数',
      dataIndex: 'daily_rows',
      key: 'daily_rows',
      width: 110,
      align: 'right',
      sorter: true,
      sortOrder: sortOrderOf(sortBy === 'daily_rows', sortOrder),
      render: (n: number) => n.toLocaleString(),
    },
    {
      title: '份额截至',
      dataIndex: 'shares_last',
      width: 120,
      render: (d: string | null) => d ?? <Typography.Text type="secondary">无数据</Typography.Text>,
    },
    {
      title: '份额行数',
      dataIndex: 'shares_rows',
      key: 'shares_rows',
      width: 110,
      align: 'right',
      sorter: true,
      sortOrder: sortOrderOf(sortBy === 'shares_rows', sortOrder),
      render: (n: number) => n.toLocaleString(),
    },
  ];
}

export default function EtfList() {
  const [searchText, setSearchText] = useState('');
  const [keyword, setKeyword] = useState('');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sortBy, setSortBy] = useState<SortBy>('code');
  const [sortOrder, setSortOrder] = useState<SortOrder>('asc');
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setKeyword(searchText.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [searchText]);

  const { data, isLoading, error } = useEtfCoverage({
    status,
    q: keyword || undefined,
    page,
    page_size: pageSize,
    sort_by: sortBy,
    sort_order: sortOrder,
  });
  const rows = data?.rows ?? [];
  const total = data?.total ?? 0;
  const summary = data?.summary;

  const handleTableChange: TableProps<EtfCoverage>['onChange'] = (pagination, _filters, sorter) => {
    const currentSorter = Array.isArray(sorter) ? sorter[0] : sorter;
    const nextSize = pagination.pageSize ?? pageSize;
    let nextPage = nextSize !== pageSize ? 1 : (pagination.current ?? 1);
    let nextSortBy: SortBy = 'code';
    let nextSortOrder: SortOrder = 'asc';
    if (currentSorter?.order && currentSorter.columnKey) {
      const key = String(currentSorter.columnKey);
      if (key === 'daily_last' || key === 'daily_rows' || key === 'shares_rows') {
        nextSortBy = key;
        nextSortOrder = currentSorter.order === 'ascend' ? 'asc' : 'desc';
      }
    }
    if (nextSortBy !== sortBy || nextSortOrder !== sortOrder) {
      nextPage = 1;
    }
    setPageSize(nextSize);
    setPage(nextPage);
    setSortBy(nextSortBy);
    setSortOrder(nextSortOrder);
  };

  if (error) {
    return <Alert type="error" showIcon message="清单加载失败" description={String(error)} />;
  }

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <EtfMaintenanceCard />
      <Row gutter={16}>
        <Col xs={12} md={6}>
          <Card size="small">
            <Statistic
              title="在册 / 退市"
              value={summary ? `${summary.active} / ${summary.delisted}` : '—'}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small">
            <Statistic
              title="已有K线"
              value={summary ? `${summary.with_daily} / ${summary.total}` : '—'}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small">
            <Statistic
              title="已有份额"
              value={summary ? `${summary.with_shares} / ${summary.total}` : '—'}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card size="small">
            <Statistic
              title="K线 / 份额 行数(万)"
              value={
                summary
                  ? `${(summary.daily_rows / 10000).toFixed(1)} / ${(summary.shares_rows / 10000).toFixed(1)}`
                  : '—'
              }
              valueStyle={{ fontSize: 16, whiteSpace: 'nowrap' }}
            />
          </Card>
        </Col>
      </Row>

      <Card size="small">
        <Space wrap>
          <Input.Search
            allowClear
            value={searchText}
            placeholder="搜索代码或名称"
            style={{ width: 280 }}
            onChange={(e) => setSearchText(e.target.value)}
            onSearch={(value) => {
              setSearchText(value);
              setKeyword(value.trim());
              setPage(1);
            }}
          />
          <Segmented
            options={STATUS_OPTIONS}
            value={status}
            onChange={(v) => {
              setStatus(v as StatusFilter);
              setPage(1);
            }}
          />
          <Typography.Text type="secondary">共 {total} 只</Typography.Text>
        </Space>
      </Card>

      <Table<EtfCoverage>
        size="small"
        rowKey="code"
        loading={isLoading}
        columns={buildColumns(sortBy, sortOrder)}
        dataSource={rows}
        onChange={handleTableChange}
        pagination={{
          current: page,
          pageSize,
          total,
          showSizeChanger: true,
          pageSizeOptions: ['20', '50', '100', '200'],
          showTotal: (t) => `共 ${t} 只`,
        }}
        scroll={{ x: 1090 }}
        onRow={(record) => ({
          onClick: () =>
            navigate(etfDetailPath(record.code), {
              state: { from: location.pathname + location.search },
            }),
          style: { cursor: 'pointer' },
        })}
        locale={{ emptyText: <Empty description="无匹配标的" /> }}
      />
    </Space>
  );
}
