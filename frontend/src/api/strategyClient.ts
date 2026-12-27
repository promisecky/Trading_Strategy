import type { ValueOverview, ValueBacktest, ValuePoolResponse, ValueKlineResponse, ValueIndicators, ValueScheduledTask, ValueStockTrades, BottomOverview, BottomSeries, BottomBacktest, BottomScheduledTask, QuadOverview, QuadBacktest, QuadScheduledTask, QuadActions, GridInstrumentResponse, GridKlineResponse, GridPlanRequest, GridPlanResponse, GridSaved, GridSearchItem } from './types'
import { get, post, request } from './transport'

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
