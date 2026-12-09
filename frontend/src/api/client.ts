import type { SignalResponse, EtfHistoryResponse, EtfInfo, RealtimeStatus, StatsResponse, SentimentOverview, SentimentRefreshResult, EtfRefreshResult, CalendarDays, CalendarRefreshResult, ResonanceOverview, ResonanceDayDetail, TradesResponse, DataStatus, DataSettings, JobState, StartJobRequest, StartJobResponse, PortfolioBacktestResponse, RealtimeTurnoverResponse, ScheduledTaskInfo, ValueOverview, ValueBacktest, ValuePoolResponse, ValueKlineResponse, ValueIndicators, ValueScheduledTask, ValueStockTrades, SupplyOverview, EtfManageRow, EtfValidateResult, EtfAddResult, EtfDeleteResult, BottomOverview, BottomSeries, BottomBacktest, BottomScheduledTask, MaBuyOverview, MaBuyBacktest, MaBuyMatrix, MaBuyQuery, QuadOverview, QuadBacktest, QuadScheduledTask, QuadActions, GridInstrumentResponse, GridKlineResponse, GridPlanRequest, GridPlanResponse, GridSaved, GridSearchItem } from './types'

const BASE = `${__APP_BASE__}/api`

// ETF 因子链(交易所官方成交额)稳定数据起点: 展示范围对齐该日期, 避免无信号空白区
export const ETF_DATA_START = '2022-01-01'

async function parseError(res: Response): Promise<Error> {
  let msg = `API error: ${res.status}`
  try {
    const body = await res.json()
    if (body && typeof body.detail === 'string') msg = body.detail
  } catch {
    /* 忽略非 JSON 响应 */
  }
  return new Error(msg)
}

// 请求超时兜底: 后端未就绪/接口慢时不让页面无限挂起, 由 React Query 重试恢复
const DEFAULT_TIMEOUT_MS = 20_000

async function request<T>(path: string, init?: RequestInit, timeoutMs = DEFAULT_TIMEOUT_MS, signal?: AbortSignal): Promise<T> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeoutMs)
  const onAbort = () => ctrl.abort()
  signal?.addEventListener('abort', onAbort)
  try {
    const res = await fetch(`${BASE}${path}`, { ...init, signal: ctrl.signal })
    if (!res.ok) throw await parseError(res)
    return res.json()
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

async function get<T>(path: string, timeoutMs?: number, signal?: AbortSignal): Promise<T> {
  return request<T>(path, undefined, timeoutMs, signal)
}

async function post<T>(path: string, body?: unknown, timeoutMs?: number): Promise<T> {
  const hasBody = body !== undefined
  return request<T>(
    path,
    {
      method: 'POST',
      headers: hasBody ? { 'Content-Type': 'application/json' } : undefined,
      body: hasBody ? JSON.stringify(body) : undefined,
    },
    timeoutMs,
  )
}

export function fetchSignalsToday(): Promise<SignalResponse> {
  return get('/signals/today')
}

export function fetchSignalsByDate(date: string): Promise<SignalResponse> {
  return get(`/signals/${date}`)
}

export function fetchEtfHistory(code: string, days = 60, since?: string): Promise<EtfHistoryResponse> {
  const q = new URLSearchParams({ days: String(days) })
  if (since) q.set('since', since)
  return get(`/etf/${code}/history?${q}`)
}

export function fetchEtfList(): Promise<EtfInfo[]> {
  return get('/etf/list')
}

export function refreshEtf(): Promise<EtfRefreshResult> {
  return post('/etf/refresh')
}

export function fetchRealtimeStatus(): Promise<RealtimeStatus> {
  return get('/realtime/status')
}

export function fetchRealtimeTurnover(): Promise<RealtimeTurnoverResponse> {
  return get('/realtime/turnover')
}

export function fetchStats(): Promise<StatsResponse> {
  return get('/stats')
}

export function fetchMarketSentiment(since?: string): Promise<SentimentOverview> {
  const q = new URLSearchParams()
  if (since) q.set('since', since)
  return get(q.size ? `/sentiment/overview?${q}` : '/sentiment/overview')
}

export function refreshSentiment(): Promise<SentimentRefreshResult> {
  return post('/sentiment/refresh')
}

export function fetchResonance(code = '510300', since?: string): Promise<ResonanceOverview> {
  const q = new URLSearchParams({ code })
  if (since) q.set('since', since)
  return get(`/resonance/overview?${q}`)
}

export function fetchResonanceDay(code: string, date: string): Promise<ResonanceDayDetail> {
  return get(`/resonance/day?code=${code}&date=${date}`)
}

export type AlgoVersion = 'stable' | 'beta' | 'band'

export function fetchResonanceTrades(code = '510300', version: AlgoVersion = 'stable'): Promise<TradesResponse> {
  return get(`/resonance/trades?code=${code}&version=${version}`)
}

export function fetchStrategyVersions(): Promise<Record<string, AlgoVersion[]>> {
  return get('/resonance/trades/versions')
}

export function fetchCalendarDays(year: number): Promise<CalendarDays> {
  return get(`/calendar/days?year=${year}`)
}

export function refreshCalendar(): Promise<CalendarRefreshResult> {
  return post('/calendar/refresh')
}

export function fetchDataStatus(): Promise<DataStatus> {
  return get('/data/status')
}

export function fetchScheduledTasks(): Promise<ScheduledTaskInfo[]> {
  return get('/data/scheduled')
}

export function fetchPortfolioBacktest(codes?: string[]): Promise<PortfolioBacktestResponse> {
  const qs = codes?.length ? `?codes=${codes.join(',')}` : ''
  return get(`/portfolio/backtest${qs}`, 60_000)
}

export function fetchDataJobs(): Promise<JobState[]> {
  return get('/data/jobs')
}

export function fetchDataSettings(): Promise<DataSettings> {
  return get('/data/settings')
}

export function updateDataSettings(body: DataSettings): Promise<DataSettings> {
  return request<DataSettings>('/data/settings', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export function fetchSupplyOverview(weeks = 8): Promise<SupplyOverview> {
  return get(`/supply/overview?weeks=${weeks}`)
}

export function startDataJob(req: StartJobRequest): Promise<StartJobResponse> {
  return post('/data/jobs', req)
}

// ---- 价值回归(个股策略, 与 ETF 体系隔离) ----
export function fetchValueOverview(): Promise<ValueOverview> {
  return get('/value/overview', 90_000)
}

export function fetchValueBacktest(start = '2018-01-01', end?: string): Promise<ValueBacktest> {
  const q = end ? `&end=${end}` : ''
  return get(`/value/backtest?start=${start}${q}`, 90_000)
}

export function fetchValuePool(): Promise<ValuePoolResponse> {
  return get('/value/pool', 90_000)
}

export function fetchValueActivePool(): Promise<ValuePoolResponse> {
  return get('/value/active_pool', 90_000)
}

export function fetchValueKline(code: string): Promise<ValueKlineResponse> {
  return get(`/value/kline?code=${code}`, 60_000)
}

export function fetchValueIndicators(code: string): Promise<ValueIndicators> {
  return get(`/value/indicators?code=${code}`, 60_000)
}

export function fetchValueScheduled(): Promise<ValueScheduledTask[]> {
  return get('/value/scheduled', 30_000)
}

export function fetchValueStockTrades(code: string): Promise<ValueStockTrades> {
  return get(`/value/stock_trades?code=${code}`, 90_000)
}

// ---- 寻底策略(300全收益 vs 二级债基, 独立体系) ----
export function fetchBottomOverview(): Promise<BottomOverview> {
  return get('/bottom/overview', 60_000)
}

export function fetchBottomSeries(): Promise<BottomSeries> {
  return get('/bottom/series', 60_000)
}

export function fetchBottomBacktest(window: '10y' | 'full' = '10y'): Promise<BottomBacktest> {
  return get(`/bottom/backtest?window=${window}`, 60_000)
}

export function fetchBottomScheduled(): Promise<BottomScheduledTask[]> {
  return get('/bottom/scheduled', 30_000)
}

export function refreshBottom(): Promise<{ ok: boolean }> {
  return get('/bottom/refresh', 120_000)
}

// ---- 破线买入策略(年线/半年线跌破 + 止盈, 独立体系) ----
export function fetchMaBuyOverview(): Promise<MaBuyOverview> {
  return get('/mabuy/overview', 60_000)
}

export function fetchMaBuyBacktest(q: MaBuyQuery): Promise<MaBuyBacktest> {
  const p = new URLSearchParams({
    code: q.code,
    ma: String(q.ma),
    exit_rule: q.exit_rule,
    target: String(q.target),
    cost: String(q.cost ?? 0.0003),
    signal: q.signal ?? 'tr',
    buffer_pct: String(q.buffer_pct ?? 0),
    entry_timing: q.entry_timing ?? 'next_open',
    exit_timing: q.exit_timing ?? 'next_open',
  })
  if (q.stop != null) p.set('stop', String(q.stop))
  if (q.trail != null) p.set('trail', String(q.trail))
  if (q.hold != null) p.set('hold', String(q.hold))
  if (q.exit_ma != null) p.set('exit_ma', String(q.exit_ma))
  if (q.start) p.set('start', q.start)
  if (q.end) p.set('end', q.end)
  return get(`/mabuy/backtest?${p.toString()}`, 90_000)
}

export function fetchMaBuyMatrix(codes: string[], mas: number[], targets: number[], stop?: number | null,
  start?: string | null, end?: string | null): Promise<MaBuyMatrix> {
  const p = new URLSearchParams({
    codes: codes.join(','), mas: mas.join(','), targets: targets.join(','), cost: '0.0003',
  })
  if (stop != null) p.set('stop', String(stop))
  if (start) p.set('start', start)
  if (end) p.set('end', end)
  return get(`/mabuy/matrix?${p.toString()}`, 120_000)
}

export function refreshMaBuy(mode: 'seed' | 'full' = 'full'): Promise<{ started: boolean; mode?: string; reason?: string }> {
  return post(`/mabuy/refresh?mode=${mode}`, undefined, 30_000)
}

export function fetchMaBuyRefreshStatus(): Promise<{ refresh: MaBuyOverview['refresh']; rows: Record<string, { rows: number; last: string }> }> {
  return get('/mabuy/refresh/status', 30_000)
}

// ---- 四标的策略(估值回归 510300/510500 + 趋势确认 159949/588000, 独立体系) ----
export function fetchQuadOverview(): Promise<QuadOverview> {
  return get('/quad/overview', 60_000)
}

export function fetchQuadBacktest(code: string): Promise<QuadBacktest> {
  return get(`/quad/backtest?code=${code}`, 120_000)
}

export function fetchQuadActions(): Promise<QuadActions> {
  return get('/quad/actions', 60_000)
}

export function fetchQuadScheduled(): Promise<QuadScheduledTask[]> {
  return get('/quad/scheduled', 30_000)
}

export function refreshQuad(full = false): Promise<{ started: boolean; full?: boolean; reason?: string }> {
  return post(`/quad/refresh?full=${full}`, undefined, 30_000)
}

export function fetchQuadRefreshStatus(): Promise<{
  refresh: QuadOverview['refresh']
  rows: Record<string, { rows: number; last: string }>
  pb: Record<string, { rows: number; last?: string }>
}> {
  return get('/quad/refresh/status', 30_000)
}

// ---- 日K网格工作台(人定区间 / 程序画线 / 后续行情检验, 独立体系) ----
export function fetchGridInstrument(code: string, refresh = false): Promise<GridInstrumentResponse> {
  const q = refresh ? '&refresh=true' : ''
  return get(`/grid/instrument?code=${code}${q}`, 120_000)
}

export function fetchGridKline(code: string, start?: string, end?: string): Promise<GridKlineResponse> {
  const p = new URLSearchParams({ code })
  if (start) p.set('start', start)
  if (end) p.set('end', end)
  return get(`/grid/kline?${p.toString()}`, 120_000)
}

export function postGridPlan(req: GridPlanRequest): Promise<GridPlanResponse> {
  return post('/grid/plan', req, 180_000)
}

export function fetchGridSearch(q: string, limit = 10, signal?: AbortSignal): Promise<{ items: GridSearchItem[] }> {
  const p = new URLSearchParams({ q, limit: String(limit) })
  return get(`/grid/search?${p.toString()}`, 8_000, signal)
}

export function fetchGridSaved(): Promise<{ items: GridSaved[] }> {
  return get('/grid/saved', 30_000)
}

export function saveGridConfig(body: Omit<GridSaved, 'id'>): Promise<{ item: GridSaved }> {
  return post('/grid/saved', body, 30_000)
}

export function deleteGridConfig(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/grid/saved/${id}`, { method: 'DELETE' }, 30_000)
}

export function fetchEtfManageList(): Promise<EtfManageRow[]> {
  return get('/etfs')
}

export function validateEtfCode(code: string): Promise<EtfValidateResult> {
  return get(`/etfs/validate?code=${code}`)
}

export function addEtf(body: { code: string; idx?: string }): Promise<EtfAddResult> {
  return post('/etfs', body)
}

export function deleteEtf(code: string): Promise<EtfDeleteResult> {
  return request<EtfDeleteResult>(`/etfs/${code}`, { method: 'DELETE' }, 30_000)
}
