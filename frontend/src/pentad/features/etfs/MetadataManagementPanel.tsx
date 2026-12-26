import { useMemo, useState, type ReactNode } from 'react';
import {
  App as AntdApp,
  Button,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type {
  EtfBoardInfo,
  EtfCategoriesResponse,
  EtfCategoryInfo,
  EtfCategoryOptionKind,
  EtfIndustryInfo,
} from '@pentad/api/types';
import {
  useCreateCategoryOption,
  useDeleteCategoryOption,
  useSaveBoardIndustries,
  useUpdateCategoryOption,
} from '@pentad/features/etfs/useEtfCategories';

const SECONDARY_TEXT = 'var(--pentad-text-secondary)';

interface OptionModalState {
  kind: EtfCategoryOptionKind;
  mode: 'create' | 'edit';
  original?: { value: string; label: string; description: string; sort_order: number; allow_industry?: boolean; allow_board?: boolean };
}

interface Props {
  data: EtfCategoriesResponse;
}

function Section({
  title,
  hint,
  action,
  children,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 8,
        }}
      >
        <Typography.Title level={5} style={{ margin: 0, whiteSpace: 'nowrap' }}>
          {title}
        </Typography.Title>
        {action}
      </div>
      {hint && (
        <Typography.Text
          style={{ display: 'block', marginTop: 4, fontSize: 12, color: SECONDARY_TEXT }}
        >
          {hint}
        </Typography.Text>
      )}
      <div style={{ marginTop: 8 }}>{children}</div>
    </div>
  );
}

export default function MetadataManagementPanel({ data }: Props) {
  const { message } = AntdApp.useApp();
  const createOption = useCreateCategoryOption();
  const updateOption = useUpdateCategoryOption();
  const deleteOption = useDeleteCategoryOption();
  const saveBoardLinks = useSaveBoardIndustries();
  const { summary, categories, industries, boards, config } = data;

  const [optionModal, setOptionModal] = useState<OptionModalState | null>(null);
  const [optionValue, setOptionValue] = useState('');
  const [optionLabel, setOptionLabel] = useState('');
  const [optionDesc, setOptionDesc] = useState('');
  const [optionSort, setOptionSort] = useState(100);
  const [allowIndustry, setAllowIndustry] = useState(false);
  const [allowBoard, setAllowBoard] = useState(true);
  const [boardModal, setBoardModal] = useState<EtfBoardInfo | null>(null);
  const [boardIndustries, setBoardIndustries] = useState<string[]>([]);

  const industryOptions = useMemo(
    () => industries.map((item) => ({ value: item.value, label: item.label })),
    [industries],
  );
  const industryLabel = (value: string) =>
    industries.find((item) => item.value === value)?.label ?? value;
  const busy = createOption.isPending || updateOption.isPending || deleteOption.isPending;

  const openCreate = (kind: EtfCategoryOptionKind) => {
    setOptionValue('');
    setOptionLabel('');
    setOptionDesc('');
    setOptionSort(100);
    setAllowIndustry(false);
    setAllowBoard(kind === 'category');
    setOptionModal({ kind, mode: 'create' });
  };

  const openEdit = (kind: EtfCategoryOptionKind, item: EtfCategoryInfo | EtfIndustryInfo | EtfBoardInfo) => {
    setOptionValue(item.value);
    setOptionLabel(item.label);
    setOptionDesc(item.description ?? '');
    setOptionSort('sort_order' in item ? item.sort_order ?? 100 : 100);
    setAllowIndustry(
      kind === 'category' ? Boolean((item as EtfCategoryInfo).allow_industry) : false,
    );
    setAllowBoard(kind === 'category' ? Boolean((item as EtfCategoryInfo).allow_board) : true);
    setOptionModal({
      kind,
      mode: 'edit',
      original: {
        value: item.value,
        label: item.label,
        description: item.description ?? '',
        sort_order: 'sort_order' in item ? item.sort_order ?? 100 : 100,
        allow_industry:
          kind === 'category' ? Boolean((item as EtfCategoryInfo).allow_industry) : undefined,
        allow_board:
          kind === 'category' ? Boolean((item as EtfCategoryInfo).allow_board) : undefined,
      },
    });
  };

  const submitOption = () => {
    if (!optionModal) return;
    if (!optionLabel.trim()) {
      message.warning('请填写显示名称');
      return;
    }
    if (optionModal.mode === 'create' && !optionValue.trim()) {
      message.warning('请填写 value（小写字母/数字/下划线）');
      return;
    }
    const payload = {
      ...(optionModal.mode === 'create' ? { value: optionValue.trim() } : {}),
      label: optionLabel.trim(),
      description: optionDesc.trim(),
      sort_order: optionSort,
      ...(optionModal.kind === 'category'
        ? { allow_industry: allowIndustry, allow_board: allowBoard }
        : {}),
    };
    const onSuccess = () => {
      message.success(optionModal.mode === 'create' ? '选项已新增' : '选项已更新');
      setOptionModal(null);
    };
    const onError = (err: unknown) => message.error(`保存失败：${String(err)}`);
    if (optionModal.mode === 'create') {
      createOption.mutate({ kind: optionModal.kind, payload }, { onSuccess, onError });
    } else {
      updateOption.mutate(
        { kind: optionModal.kind, value: optionModal.original?.value ?? optionValue, payload },
        { onSuccess, onError },
      );
    }
  };

  const removeOption = (kind: EtfCategoryOptionKind, value: string) => {
    deleteOption.mutate(
      { kind, value },
      {
        onSuccess: () => message.success('选项已删除'),
        onError: (err) => message.error(`删除失败：${String(err)}`),
      },
    );
  };

  const openBoardLinks = (board: EtfBoardInfo) => {
    setBoardModal(board);
    setBoardIndustries(board.linked_industries.map((item) => item.value));
  };

  const submitBoardLinks = () => {
    if (!boardModal) return;
    saveBoardLinks.mutate(
      { board: boardModal.value, industries: boardIndustries },
      {
        onSuccess: (res) => {
          message.success(
            res.changed ? '板块关联行业已更新，已写入待修复变化' : '板块关联行业未变化',
          );
          setBoardModal(null);
        },
        onError: (err) => message.error(`保存失败：${String(err)}`),
      },
    );
  };

  const categoryColumns: ColumnsType<EtfCategoryInfo> = [
    { title: 'value', dataIndex: 'value', width: 140, render: (v: string) => <code>{v}</code> },
    { title: '显示名称', dataIndex: 'label', width: 120 },
    { title: '说明', dataIndex: 'description', ellipsis: true },
    {
      title: '下拉关联',
      key: 'allow',
      width: 150,
      render: (_, row) => (
        <Space size={4} wrap>
          {row.allow_industry && <Tag color="blue">行业</Tag>}
          {row.allow_board && <Tag color="geekblue">板块</Tag>}
          {!row.allow_industry && !row.allow_board && (
            <Typography.Text type="secondary">—</Typography.Text>
          )}
        </Space>
      ),
    },
    {
      title: '数量',
      key: 'count',
      width: 72,
      render: (_, row) => summary.category_counts[row.value] ?? 0,
    },
    {
      title: '操作',
      key: 'action',
      width: 112,
      render: (_, row) => (
        <Space size={8}>
          <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openEdit('category', row)}>
            编辑
          </Button>
          <Popconfirm title={`删除分类 ${row.label}？`} onConfirm={() => removeOption('category', row.value)}>
            <Button type="link" danger size="small" style={{ padding: 0 }} loading={busy}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const industryColumns: ColumnsType<EtfIndustryInfo> = [
    { title: 'value', dataIndex: 'value', width: 150, render: (v: string) => <code>{v}</code> },
    { title: '显示名称', dataIndex: 'label', width: 140 },
    { title: '说明', dataIndex: 'description', ellipsis: true },
    {
      title: '主行业 ETF',
      key: 'count',
      width: 96,
      render: (_, row) => summary.industry_counts[row.value] ?? 0,
    },
    {
      title: '操作',
      key: 'action',
      width: 112,
      render: (_, row) => (
        <Space size={8}>
          <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openEdit('industry', row)}>
            编辑
          </Button>
          <Popconfirm title={`删除行业 ${row.label}？`} onConfirm={() => removeOption('industry', row.value)}>
            <Button type="link" danger size="small" style={{ padding: 0 }} loading={busy}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const boardColumns: ColumnsType<EtfBoardInfo> = [
    { title: 'value', dataIndex: 'value', width: 120, render: (v: string) => <code>{v}</code> },
    { title: '显示名称', dataIndex: 'label', width: 120 },
    { title: '说明', dataIndex: 'description', width: 220, ellipsis: true },
    {
      title: '小宽基',
      key: 'broad',
      width: 76,
      render: (_, row) => config.board_broad_counts[row.value] ?? 0,
    },
    {
      title: '关联行业',
      key: 'links',
      render: (_, row) => (
        <Space size={[4, 4]} wrap>
          {row.linked_industries.length === 0 ? (
            <Typography.Text type="secondary">—</Typography.Text>
          ) : (
            row.linked_industries.map((linked) => (
              <Tag key={linked.value} style={{ marginInlineEnd: 0, fontSize: 11 }}>
                {linked.label}
              </Tag>
            ))
          )}
        </Space>
      ),
    },
    {
      title: '操作',
      key: 'action',
      width: 170,
      render: (_, row) => (
        <Space size={8}>
          <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openBoardLinks(row)}>
            关联行业
          </Button>
          <Button type="link" size="small" style={{ padding: 0 }} onClick={() => openEdit('board', row)}>
            编辑
          </Button>
          <Popconfirm title={`删除板块 ${row.label}？`} onConfirm={() => removeOption('board', row.value)}>
            <Button type="link" danger size="small" style={{ padding: 0 }} loading={busy}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={22} style={{ width: '100%' }}>
      <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
        下拉元数据与关联在这里维护；分类/行业/板块/暴露/关联行业变更会立即影响后端校验，
        其中会影响排名的改动会递增分类版本并写入待修复变化，需在数据字典页触发重建后生效。
      </Typography.Text>

      <Section
        title="分类定义"
        hint="单值策略身份；可配置该分类是否显示行业/板块下拉"
        action={
          <Button size="small" onClick={() => openCreate('category')}>
            新增分类
          </Button>
        }
      >
        <Table<EtfCategoryInfo>
          size="small"
          rowKey="value"
          pagination={false}
          columns={categoryColumns}
          dataSource={categories}
          scroll={{ x: 820 }}
        />
      </Section>

      <Section
        title="行业定义"
        hint="主行业与多行业暴露共用同一行业枚举"
        action={
          <Button size="small" onClick={() => openCreate('industry')}>
            新增行业
          </Button>
        }
      >
        <Table<EtfIndustryInfo>
          size="small"
          rowKey="value"
          pagination={false}
          columns={industryColumns}
          dataSource={industries}
          scroll={{ x: 720 }}
        />
      </Section>

      <Section
        title="板块与关联行业"
        hint="只有带 board 的小宽基参与拆分联动；大宽基不参与"
        action={
          <Button size="small" onClick={() => openCreate('board')}>
            新增板块
          </Button>
        }
      >
        <Table<EtfBoardInfo>
          size="small"
          rowKey="value"
          pagination={false}
          columns={boardColumns}
          dataSource={boards}
          scroll={{ x: 920 }}
        />
        <Typography.Text style={{ display: 'block', marginTop: 6, fontSize: 12, color: SECONDARY_TEXT }}>
          当前无 board 的大宽基共 {config.large_broad_count} 只，不参与联动。
        </Typography.Text>
      </Section>

      <Modal
        title={
          optionModal
            ? `${optionModal.mode === 'create' ? '新增' : '编辑'}${
                optionModal.kind === 'category' ? '分类' : optionModal.kind === 'industry' ? '行业' : '板块'
              }`
            : ''
        }
        open={Boolean(optionModal)}
        onCancel={() => setOptionModal(null)}
        onOk={submitOption}
        confirmLoading={createOption.isPending || updateOption.isPending}
        okText="保存"
        cancelText="取消"
        width={520}
      >
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '72px minmax(0, 1fr)',
            gap: '10px 12px',
            alignItems: 'center',
            width: '100%',
          }}
        >
          <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap' }}>value</span>
          <Input
            value={optionValue}
            disabled={optionModal?.mode === 'edit'}
            placeholder="小写字母/数字/下划线，例如 semiconductor"
            onChange={(event) => setOptionValue(event.target.value)}
          />
          <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap' }}>显示名称</span>
          <Input value={optionLabel} onChange={(event) => setOptionLabel(event.target.value)} />
          <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap', alignSelf: 'start', paddingTop: 4 }}>
            说明
          </span>
          <Input.TextArea
            rows={2}
            value={optionDesc}
            onChange={(event) => setOptionDesc(event.target.value)}
          />
          <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap' }}>排序</span>
          <InputNumber
            style={{ width: 120 }}
            min={0}
            max={9999}
            value={optionSort}
            onChange={(value) => setOptionSort(Number(value ?? 100))}
          />
          {optionModal?.kind === 'category' && (
            <>
              <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap' }}>行业下拉</span>
              <Space size={8} wrap>
                <Switch checked={allowIndustry} onChange={setAllowIndustry} />
                <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
                  需要主行业与行业暴露（当前仅行业主题使用）
                </Typography.Text>
              </Space>
              <span style={{ color: SECONDARY_TEXT, whiteSpace: 'nowrap' }}>板块下拉</span>
              <Space size={8} wrap>
                <Switch checked={allowBoard} onChange={setAllowBoard} />
                <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
                  允许选择板块归属
                </Typography.Text>
              </Space>
            </>
          )}
        </div>
      </Modal>

      <Modal
        title={boardModal ? `编辑关联行业 · ${boardModal.label}` : ''}
        open={Boolean(boardModal)}
        onCancel={() => setBoardModal(null)}
        onOk={submitBoardLinks}
        confirmLoading={saveBoardLinks.isPending}
        okText="保存"
        cancelText="取消"
        width={600}
      >
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Typography.Text style={{ fontSize: 13, color: SECONDARY_TEXT }}>
            小宽基命中任一关联行业的拆分风险时扣 {data.config.rules.board_split_penalty.toFixed(2)}；
            修改会写入待修复变化并需要重建历史。
          </Typography.Text>
          <Select
            mode="multiple"
            style={{ width: '100%' }}
            value={boardIndustries}
            options={industryOptions}
            placeholder="选择关联行业"
            onChange={setBoardIndustries}
          />
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
            当前已选：{boardIndustries.length ? boardIndustries.map(industryLabel).join('、') : '无'}
          </Typography.Text>
        </Space>
      </Modal>
    </Space>
  );
}
