import { useMemo, useState, type ReactNode } from 'react';
import {
  Alert,
  App as AntdApp,
  Button,
  Checkbox,
  Collapse,
  Input,
  Popconfirm,
  Select,
  Space,
  Tag,
  Typography,
} from 'antd';
import type {
  EtfCategoriesResponse,
  EtfCategoryAgentChange,
  EtfCategoryAgentChatResponse,
  EtfCategoryAgentContext,
  EtfCategoryAgentSettings,
} from '@pentad/api/types';
import {
  useApplyCategoryAgentChanges,
  useCategoryAgentConfig,
  useChatCategoryAgent,
} from '@pentad/features/etfs/useEtfCategories';

const STORAGE_KEY = 'pentad.etf-category.agent.v1';
const SECONDARY_TEXT = 'var(--pentad-text-secondary)';
const BORDER_COLOR = 'var(--pentad-border)';

const DEFAULT_SETTINGS: EtfCategoryAgentSettings = {
  provider: 'deepseek',
  apiKey: '',
  model: '',
  baseUrl: '',
};

function loadSettings(): EtfCategoryAgentSettings {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return { ...DEFAULT_SETTINGS };
    const parsed = JSON.parse(raw) as Partial<EtfCategoryAgentSettings>;
    return {
      provider: parsed.provider || 'deepseek',
      apiKey: parsed.apiKey || '',
      model: parsed.model || '',
      baseUrl: parsed.baseUrl || '',
    };
  } catch {
    return { ...DEFAULT_SETTINGS };
  }
}

function Section({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <Typography.Title level={5} style={{ margin: 0, whiteSpace: 'nowrap' }}>
        {title}
      </Typography.Title>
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

function describeChange(change: EtfCategoryAgentChange, data: EtfCategoriesResponse): string {
  const payload = change.payload;
  const code = String(payload.code ?? '');
  const codeName = data.rows.find((row) => row.code === code)?.name;
  if (change.action === 'set_classification') {
    const category = data.categories.find((item) => item.value === payload.category)?.label ?? payload.category;
    const industry = payload.industry
      ? data.industries.find((item) => item.value === payload.industry)?.label ?? payload.industry
      : null;
    const board = payload.board
      ? data.boards.find((item) => item.value === payload.board)?.label ?? payload.board
      : null;
    const extra = [industry, board].filter(Boolean).join(' / ');
    return `${code}${codeName ? ` ${codeName}` : ''}：分类 → ${category}${extra ? `（${extra}）` : ''}`;
  }
  if (change.action === 'set_exposures') {
    const exposures = Array.isArray(payload.exposures) ? payload.exposures : [];
    const parts = exposures.map((item) => {
      const row = item as { industry?: string; weight?: number };
      const label =
        data.industries.find((option) => option.value === row.industry)?.label ?? row.industry ?? '?';
      return `${label} ${Math.round((Number(row.weight) || 0) * 100)}%`;
    });
    return `${code}${codeName ? ` ${codeName}` : ''}：行业暴露 → ${parts.join(' · ')}`;
  }
  const board = data.boards.find((item) => item.value === payload.board)?.label ?? payload.board;
  const industries = Array.isArray(payload.industries) ? payload.industries : [];
  const labels = industries.map(
    (value) => data.industries.find((item) => item.value === value)?.label ?? value,
  );
  return `板块 ${board} 关联行业 → ${labels.join('、') || '无'}`;
}

interface Props {
  data: EtfCategoriesResponse;
  context: EtfCategoryAgentContext;
}

export default function AgentPanel({ data, context }: Props) {
  const { message } = AntdApp.useApp();
  const configQuery = useCategoryAgentConfig();
  const chatMutation = useChatCategoryAgent();
  const applyMutation = useApplyCategoryAgentChanges();
  const [settings, setSettings] = useState<EtfCategoryAgentSettings>(() => loadSettings());
  const [prompt, setPrompt] = useState('');
  const [result, setResult] = useState<EtfCategoryAgentChatResponse | null>(null);
  const [selectedChanges, setSelectedChanges] = useState<number[]>([]);
  const [appliedSummary, setAppliedSummary] = useState<string | null>(null);
  const config = configQuery.data;

  const updateSettings = (patch: Partial<EtfCategoryAgentSettings>) => {
    setSettings((prev) => {
      const next = { ...prev, ...patch };
      try {
        window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      } catch {
        // 浏览器禁用存储时仍可本次会话使用
      }
      return next;
    });
  };

  const copyText = async (text: string, label: string) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(`${label}已复制`);
    } catch {
      message.warning('浏览器剪贴板不可用，请手动选择复制');
    }
  };

  const contextSummary = useMemo(() => {
    const labelOf = (list: Array<{ value: string; label: string }>, value: unknown) =>
      list.find((item) => item.value === value)?.label ?? String(value);
    const tabLabel: Record<string, string> = {
      list: '分类清单',
      exposures: '行业暴露',
      config: '规则与配置',
      manage: '管理与 Agent',
    };
    const filters = Object.entries(context.filters).filter(
      ([key, value]) =>
        !['page', 'page_size'].includes(key) &&
        value !== undefined &&
        value !== null &&
        value !== '' &&
        value !== 'all',
    );
    const filterText = filters.length
      ? filters
          .map(([key, value]) => {
            if (key === 'category') return `分类：${labelOf(data.categories, value)}`;
            if (key === 'industry' || key === 'exposure_industry') {
              return `行业：${labelOf(data.industries, value)}`;
            }
            if (key === 'board') return `板块：${labelOf(data.boards, value)}`;
            if (key === 'q' || key === 'exposure_q') return `搜索：${String(value)}`;
            if (key === 'exposure_multi_only') return '仅多行业';
            return `${key}=${String(value)}`;
          })
          .join('，')
      : '无筛选';
    const tab = tabLabel[context.active_tab ?? ''] ?? context.active_tab ?? '—';
    return `当前 tab：${tab} · 筛选：${filterText} · 可见 ${context.visible_codes.length} 只 · 已选 ${context.selected_codes.length} 只`;
  }, [context, data.boards, data.categories, data.industries]);

  const send = (text?: string) => {
    const content = (text ?? prompt).trim();
    if (!content) {
      message.warning('请输入分析/纠错目标');
      return;
    }
    setAppliedSummary(null);
    chatMutation.mutate(
      {
        provider: settings.provider || config?.provider || 'deepseek',
        api_key: settings.apiKey.trim() || undefined,
        model: settings.model.trim() || undefined,
        base_url: settings.baseUrl.trim() || undefined,
        message: content,
        context,
      },
      {
        onSuccess: (response) => {
          setResult(response);
          setSelectedChanges(response.changes.map((_, index) => index));
        },
        onError: (err) => message.error(`Agent 调用失败：${String(err)}`),
      },
    );
  };

  const applySelected = () => {
    if (!result) return;
    const changes = result.changes.filter((_, index) => selectedChanges.includes(index));
    if (!changes.length) return;
    applyMutation.mutate(changes, {
      onSuccess: (res) => {
        setAppliedSummary(`已应用 ${res.applied} 条变更；如需影响排名/全天候，请在数据字典页触发重建。`);
        message.success(`已应用 ${res.applied} 条变更`);
        setSelectedChanges([]);
      },
      onError: (err) => message.error(`应用失败：${String(err)}`),
    });
  };

  const toggleChange = (index: number, checked: boolean) => {
    setSelectedChanges((prev) =>
      checked ? [...new Set([...prev, index])].sort((a, b) => a - b) : prev.filter((item) => item !== index),
    );
  };

  const protocolText = config
    ? JSON.stringify(config.response_protocol, null, 2)
    : '';

  return (
    <Space direction="vertical" size={22} style={{ width: '100%' }}>
      <Section title="Agent 配置" hint="目前预置 DeepSeek；可后续用后端环境变量提供密钥">
        <div
          style={{
            border: `1px solid ${BORDER_COLOR}`,
            borderRadius: 8,
            padding: '12px 14px',
          }}
        >
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: '72px minmax(0, 1fr)',
              gap: '10px 12px',
              alignItems: 'center',
            }}
          >
            <span style={{ color: SECONDARY_TEXT }}>供应商</span>
            <Space size={8} wrap>
              <Select
                style={{ width: 180, maxWidth: '100%' }}
                value={settings.provider || config?.provider || 'deepseek'}
                options={(config?.providers ?? [{ value: 'deepseek', label: 'DeepSeek' }]).map((item) => ({
                  value: item.value,
                  label: item.label,
                }))}
                onChange={(provider) => updateSettings({ provider })}
              />
              {config && (
                <Tag color={config.env_api_key_configured ? 'green' : 'default'}>
                  环境变量密钥：{config.env_api_key_configured ? '已配置' : '未配置'}
                </Tag>
              )}
            </Space>
            <span style={{ color: SECONDARY_TEXT }}>API Key</span>
            <Space direction="vertical" size={4} style={{ width: '100%', minWidth: 0 }}>
              <Input.Password
                style={{ width: '100%', maxWidth: 360 }}
                placeholder={
                  config?.env_api_key_configured
                    ? '后端环境变量已配置，可留空'
                    : '输入 DeepSeek API Key'
                }
                value={settings.apiKey}
                onChange={(event) => updateSettings({ apiKey: event.target.value })}
              />
              <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
                仅保存在浏览器 localStorage，随请求发送到本机后端；不写入数据库或代码
              </Typography.Text>
            </Space>
            <span style={{ color: SECONDARY_TEXT }}>模型</span>
            <Input
              style={{ width: '100%', maxWidth: 240 }}
              placeholder={config?.default_model ?? 'deepseek-chat'}
              value={settings.model}
              onChange={(event) => updateSettings({ model: event.target.value })}
            />
            <span style={{ color: SECONDARY_TEXT }}>Base URL</span>
            <Input
              style={{ width: '100%', maxWidth: 360 }}
              placeholder={config?.default_base_url ?? 'https://api.deepseek.com/chat/completions'}
              value={settings.baseUrl}
              onChange={(event) => updateSettings({ baseUrl: event.target.value })}
            />
          </div>
        </div>
      </Section>

      <Section title="提示词与协议" hint={config ? `版本 ${config.prompt_version}` : '加载中'}>
        {config ? (
          <Space direction="vertical" size={10} style={{ width: '100%' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
              <Typography.Text strong style={{ fontSize: 13 }}>
                系统提示词（分类准则 / 能力 / 规则 / 变更协议）
              </Typography.Text>
              <Button size="small" onClick={() => copyText(config.system_prompt, '系统提示词')}>
                复制
              </Button>
            </div>
            <div
              style={{
                border: `1px solid ${BORDER_COLOR}`,
                borderRadius: 8,
                padding: '10px 12px',
                maxHeight: 220,
                overflowY: 'auto',
                whiteSpace: 'pre-wrap',
                overflowWrap: 'anywhere',
                fontSize: 12,
                lineHeight: 1.65,
                color: SECONDARY_TEXT,
              }}
            >
              {config.system_prompt}
            </div>
            <Space size={[8, 8]} wrap>
              {(
                [
                  ['analyze', '分析提示词'],
                  ['correct', '纠错提示词'],
                  ['optimize_exposure', '优化行业暴露提示词'],
                ] as const
              ).map(([key, label]) => (
                <Space key={key} size={4}>
                  <Button size="small" onClick={() => setPrompt(config.task_prompts[key])}>
                    使用{label}
                  </Button>
                  <Button
                    size="small"
                    type="text"
                    onClick={() => copyText(config.task_prompts[key], label)}
                  >
                    复制
                  </Button>
                </Space>
              ))}
            </Space>
            <Collapse
              size="small"
              items={[
                {
                  key: 'protocol',
                  label: 'Agent 请求 / 响应协议（后端与前端一致）',
                  children: (
                    <pre
                      style={{
                        margin: 0,
                        whiteSpace: 'pre-wrap',
                        fontSize: 12,
                        lineHeight: 1.55,
                      }}
                    >
                      {protocolText}
                    </pre>
                  ),
                },
              ]}
            />
          </Space>
        ) : (
          <Typography.Text style={{ color: SECONDARY_TEXT }}>提示词加载中…</Typography.Text>
        )}
      </Section>

      <Section title="手动分析 / 纠错 / 优化" hint="手动触发；结果先预览，确认后才会应用">
        <Space direction="vertical" size={10} style={{ width: '100%' }}>
          <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
            {contextSummary}
          </Typography.Text>
          <Input.TextArea
            rows={4}
            placeholder="输入分析或纠错要求，或点击上方提示词自动填入；页面筛选条件和范围数据会随请求传给 Agent"
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
          />
          <Space size={8} wrap>
            <Button type="primary" loading={chatMutation.isPending} onClick={() => send()}>
              发送给 Agent
            </Button>
            {(['analyze', 'correct', 'optimize_exposure'] as const).map((key) => (
              <Button
                key={key}
                disabled={!config || chatMutation.isPending}
                onClick={() => send(config?.task_prompts[key])}
              >
                {key === 'analyze' ? '分析当前范围' : key === 'correct' ? '纠错' : '优化行业暴露'}
              </Button>
            ))}
          </Space>
          {chatMutation.error && (
            <Alert
              type="error"
              showIcon
              message="Agent 调用失败"
              description={String(chatMutation.error)}
            />
          )}
          {result && (
            <div
              style={{
                border: `1px solid ${BORDER_COLOR}`,
                borderRadius: 8,
                padding: '12px 14px',
              }}
            >
              <Space direction="vertical" size={8} style={{ width: '100%' }}>
                <Space size={8} wrap>
                  <Tag>{result.provider}</Tag>
                  <Tag>{result.model}</Tag>
                  {result.usage && result.usage.prompt_tokens > 0 && (
                    <Typography.Text style={{ fontSize: 12, color: SECONDARY_TEXT }}>
                      输入 {result.usage.prompt_tokens.toLocaleString()} tokens · 缓存命中{' '}
                      {result.usage.prompt_cache_hit_tokens.toLocaleString()} · 未命中{' '}
                      {result.usage.prompt_cache_miss_tokens.toLocaleString()} · 输出{' '}
                      {result.usage.completion_tokens.toLocaleString()}
                    </Typography.Text>
                  )}
                </Space>
                <Typography.Paragraph style={{ margin: 0, whiteSpace: 'pre-wrap', fontSize: 13 }}>
                  {result.reply}
                </Typography.Paragraph>
                {result.warnings.length > 0 && (
                  <Alert
                    type="warning"
                    showIcon
                    message="Agent 解析提示"
                    description={result.warnings.join('；')}
                  />
                )}
                {result.changes.length > 0 && (
                  <div>
                    <Typography.Text strong style={{ display: 'block', marginBottom: 6, fontSize: 13 }}>
                      建议变更（勾选后手动应用）
                    </Typography.Text>
                    <Space direction="vertical" size={6} style={{ width: '100%' }}>
                      {result.changes.map((change, index) => (
                        <div
                          key={`${change.action}-${index}`}
                          style={{
                            display: 'flex',
                            alignItems: 'flex-start',
                            gap: 8,
                            padding: '8px 10px',
                            border: `1px solid ${BORDER_COLOR}`,
                            borderRadius: 6,
                          }}
                        >
                          <Checkbox
                            checked={selectedChanges.includes(index)}
                            onChange={(event) => toggleChange(index, event.target.checked)}
                          />
                          <div style={{ minWidth: 0 }}>
                            <Space size={6} wrap>
                              <Tag color="blue">{change.action}</Tag>
                              <Typography.Text style={{ fontSize: 13 }}>
                                {describeChange(change, data)}
                              </Typography.Text>
                            </Space>
                            {change.reason && (
                              <Typography.Text
                                style={{ display: 'block', marginTop: 2, fontSize: 12, color: SECONDARY_TEXT }}
                              >
                                依据：{change.reason}
                              </Typography.Text>
                            )}
                          </div>
                        </div>
                      ))}
                    </Space>
                    <Space size={8} style={{ marginTop: 8 }} wrap>
                      <Popconfirm
                        title="应用选中的分类/暴露变更？"
                        description="会写入数据库并记录待修复变化；历史排名与全天候需要重建后生效。"
                        onConfirm={applySelected}
                      >
                        <Button
                          type="primary"
                          disabled={selectedChanges.length === 0}
                          loading={applyMutation.isPending}
                        >
                          应用选中变更（{selectedChanges.length}）
                        </Button>
                      </Popconfirm>
                      <Button
                        size="small"
                        onClick={() => setSelectedChanges(result.changes.map((_, i) => i))}
                      >
                        全选
                      </Button>
                      <Button size="small" onClick={() => setSelectedChanges([])}>
                        清空
                      </Button>
                    </Space>
                  </div>
                )}
                {appliedSummary && <Alert type="success" showIcon message={appliedSummary} />}
              </Space>
            </div>
          )}
        </Space>
      </Section>
    </Space>
  );
}
