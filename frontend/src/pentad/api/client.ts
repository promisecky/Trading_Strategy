import type {
  AllWeatherDayDetail,
  RebalanceEventsResponse,
  AllWeatherDaysPayload,
  CalendarMeta,
  CalendarMonth,
  CalendarYear,
  EtfCategoryAgentApplyResponse,
  EtfCategoryAgentChange,
  EtfCategoryAgentChatRequest,
  EtfCategoryAgentChatResponse,
  EtfCategoryAgentConfig,
  EtfCategoryAssociationInput,
  EtfCategoryAssociationResponse,
  EtfCategoryOptionInput,
  EtfCategoryOptionKind,
  EtfCategoriesQuery,
  EtfCategoriesResponse,
  EtfCoverage,
  EtfCoveragePageResponse,
  EtfCoverageQuery,
  EtfBoardIndustriesResponse,
  EtfIndustryExposureSaveResponse,
  EtfIndustryExposuresQuery,
  EtfIndustryExposuresResponse,
  EtfBoardValue,
  KlinePeriod,
  KlineResponse,
  MacdStatesResponse,
  MacroDailyPage,
  MacroHistoryResponse,
  RankingFactors,
  RankingMeta,
  RankingPage,
  RankingRunPage,
  RankingStrategy,
  SharesResponse,
} from './types';

// 集成到主后端后, Pentad 后端挂在 /api/pentad(子应用内部路由仍为 /api/...);
// 主应用子路径部署(VITE_APP_BASE)由 __APP_BASE__ 同步注入, 与 transport.ts 同源。
const API_BASE = `${__APP_BASE__}/api/pentad`;
const TIMEOUT_MS = 20000;
/** 全市场筛选/评分首次计算约 10 秒, 与普通查询分档, 避免日期切换被误判为失败。 */
const HEAVY_TIMEOUT_MS = 60000;

function withBase(path: string): string {
  return path.startsWith('/api') ? `${API_BASE}${path}` : path;
}

async function request<T>(path: string, init?: RequestInit, timeoutMs = TIMEOUT_MS): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(withBase(path), { cache: 'no-store', ...init, signal: controller.signal });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`${res.status} ${text.slice(0, 200)}`);
    }
    return (await res.json()) as T;
  } finally {
    window.clearTimeout(timer);
  }
}

export function getJson<T>(path: string, timeoutMs?: number): Promise<T> {
  return request<T>(path, undefined, timeoutMs);
}

/** Ops 手动触发：长任务提交后立即返回 task_id。 */
export function postJson<T>(path: string, body?: unknown, timeoutMs = HEAVY_TIMEOUT_MS): Promise<T> {
  return request<T>(
    path,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    },
    timeoutMs,
  );
}

export function putJson<T>(path: string, body?: unknown, timeoutMs = HEAVY_TIMEOUT_MS): Promise<T> {
  return request<T>(
    path,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    },
    timeoutMs,
  );
}

export function deleteJson<T>(path: string): Promise<T> {
  return request<T>(path, { method: 'DELETE' });
}

export const fetchEtfs = () => getJson<EtfCoverage[]>('/api/etfs');

export const fetchEtfCoverage = (params: EtfCoverageQuery = {}) => {
  const search = new URLSearchParams();
  if (params.status && params.status !== 'all') search.set('status', params.status);
  if (params.q?.trim()) search.set('q', params.q.trim());
  if (params.page) search.set('page', String(params.page));
  if (params.page_size) search.set('page_size', String(params.page_size));
  if (params.sort_by) search.set('sort_by', params.sort_by);
  if (params.sort_order) search.set('sort_order', params.sort_order);
  const query = search.toString();
  return getJson<EtfCoveragePageResponse>(
    `/api/etfs/coverage${query ? `?${query}` : ''}`,
  );
};

export const fetchEtfCategories = (params: EtfCategoriesQuery = {}) => {
  const search = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 50),
  });
  if (params.category) search.set('category', params.category);
  if (params.industry) search.set('industry', params.industry);
  if (params.board) search.set('board', params.board);
  if (params.q) search.set('q', params.q);
  if (params.unclassified) search.set('unclassified', 'true');
  return getJson<EtfCategoriesResponse>(`/api/etfs/categories?${search.toString()}`);
};

export const fetchIndustryExposures = (params: EtfIndustryExposuresQuery = {}) => {
  const search = new URLSearchParams({
    page: String(params.page ?? 1),
    page_size: String(params.page_size ?? 50),
  });
  if (params.industry) search.set('industry', params.industry);
  if (params.multi_only) search.set('multi_only', 'true');
  if (params.q?.trim()) search.set('q', params.q.trim());
  return getJson<EtfIndustryExposuresResponse>(
    `/api/etfs/categories/exposures?${search.toString()}`,
  );
};

export const saveCategoryAssociation = (payload: EtfCategoryAssociationInput) =>
  postJson<EtfCategoryAssociationResponse>('/api/etfs/categories/associations', payload);

export const deleteCategoryAssociation = (code: string) =>
  deleteJson<{ deleted: string }>(`/api/etfs/categories/associations/${encodeURIComponent(code)}`);

export const saveIndustryExposures = (
  code: string,
  exposures: Array<{ industry: string; weight: number }>,
) =>
  putJson<EtfIndustryExposureSaveResponse>(
    `/api/etfs/categories/exposures/${encodeURIComponent(code)}`,
    { exposures },
  );

export const createCategoryOption = (
  kind: EtfCategoryOptionKind,
  payload: EtfCategoryOptionInput,
) =>
  postJson<{ option: Record<string, unknown> }>(
    `/api/etfs/categories/options/${kind}`,
    payload,
  );

export const updateCategoryOption = (
  kind: EtfCategoryOptionKind,
  value: string,
  payload: EtfCategoryOptionInput,
) =>
  putJson<{ option: Record<string, unknown> }>(
    `/api/etfs/categories/options/${kind}/${encodeURIComponent(value)}`,
    payload,
  );

export const deleteCategoryOption = (kind: EtfCategoryOptionKind, value: string) =>
  deleteJson<{ deleted: string }>(
    `/api/etfs/categories/options/${kind}/${encodeURIComponent(value)}`,
  );

export const saveBoardIndustries = (board: EtfBoardValue, industries: string[]) =>
  putJson<EtfBoardIndustriesResponse>(
    `/api/etfs/categories/boards/${encodeURIComponent(board)}/industries`,
    { industries },
  );

export const fetchCategoryAgentConfig = () =>
  getJson<EtfCategoryAgentConfig>('/api/etfs/categories/agent/config');

export const chatCategoryAgent = (payload: EtfCategoryAgentChatRequest) =>
  postJson<EtfCategoryAgentChatResponse>('/api/etfs/categories/agent/chat', payload, 120000);

export const applyCategoryAgentChanges = (changes: EtfCategoryAgentChange[]) =>
  postJson<EtfCategoryAgentApplyResponse>('/api/etfs/categories/agent/apply', { changes });

export const fetchAllWeatherDays = (params: {
  page: number;
  pageSize: number;
  status?: string | null;
}) => {
  const search = new URLSearchParams({
    page: String(params.page),
    page_size: String(params.pageSize),
  });
  if (params.status) search.set('status', params.status);
  return getJson<AllWeatherDaysPayload>(`/api/allweather/days?${search.toString()}`);
};

export const fetchAllWeatherRebalances = (start: string, end: string) =>
  getJson<RebalanceEventsResponse>(
    `/api/allweather/rebalances?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`,
  );

export const fetchAllWeatherDay = (date: string, strategy?: string | null) =>
  getJson<AllWeatherDayDetail>(
    `/api/allweather/days/${encodeURIComponent(date)}${strategy ? `?strategy=${encodeURIComponent(strategy)}` : ''}`,
  );

export const fetchShares = (code: string, limit: number) =>
  getJson<SharesResponse>(`/api/etfs/${code}/shares?limit=${limit}`);

export const fetchKline = (code: string, period: KlinePeriod, limit: number, live = false, end?: string | null) =>
  getJson<KlineResponse>(
    `/api/etfs/${code}/kline?period=${period}&limit=${limit}${live ? '&live=1' : ''}${end ? `&end=${end}` : ''}`,
  );

export const fetchMacdStates = (code: string) =>
  getJson<MacdStatesResponse>(`/api/etfs/${code}/macd-states`);

export const fetchRankingMeta = (strategy: RankingStrategy) =>
  getJson<RankingMeta>(`/api/rankings/meta?strategy=${strategy}`);

export const fetchRankingFactors = (strategy: RankingStrategy, date: string) =>
  getJson<RankingFactors>(
    `/api/rankings/factors?strategy=${strategy}&date=${encodeURIComponent(date)}`,
    HEAVY_TIMEOUT_MS,
  );

export const fetchRankingRuns = (params: {
  strategy: RankingStrategy;
  page: number;
  pageSize: number;
  status?: string | null;
}) => {
  const search = new URLSearchParams({
    strategy: params.strategy,
    page: String(params.page),
    page_size: String(params.pageSize),
  });
  if (params.status) search.set('status', params.status);
  return getJson<RankingRunPage>(`/api/rankings/runs?${search.toString()}`);
};

export const fetchRankingPage = (params: {
  strategy: RankingStrategy;
  date?: string | null;
  page: number;
  pageSize: number;
  q?: string;
}) => {
  const search = new URLSearchParams({
    strategy: params.strategy,
    page: String(params.page),
    page_size: String(params.pageSize),
  });
  if (params.date) search.set('date', params.date);
  if (params.q?.trim()) search.set('q', params.q.trim());
  return getJson<RankingPage>(`/api/rankings?${search.toString()}`);
};

export const fetchMacroDaily = (params: {
  page: number;
  pageSize: number;
  start?: string | null;
  end?: string | null;
}) => {
  const search = new URLSearchParams({
    page: String(params.page),
    page_size: String(params.pageSize),
  });
  if (params.start) search.set('start', params.start);
  if (params.end) search.set('end', params.end);
  return getJson<MacroDailyPage>(`/api/macro/daily?${search.toString()}`);
};

export const fetchMacroHistory = (params: { start?: string | null; end?: string | null }) => {
  const search = new URLSearchParams();
  if (params.start) search.set('start', params.start);
  if (params.end) search.set('end', params.end);
  const suffix = search.toString();
  return getJson<MacroHistoryResponse>(`/api/macro/history${suffix ? `?${suffix}` : ''}`);
};

export const fetchCalendarMeta = () => getJson<CalendarMeta>('/api/calendar/meta');

export const fetchCalendarMonth = (month: string) =>
  getJson<CalendarMonth>(`/api/calendar/month?month=${encodeURIComponent(month)}`);

export const fetchCalendarYear = (year: string) =>
  getJson<CalendarYear>(`/api/calendar/year?year=${encodeURIComponent(year)}`);
