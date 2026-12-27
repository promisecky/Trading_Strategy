import type { SignalResponse, EtfHistoryResponse, EtfInfo, RealtimeStatus, StatsResponse, SentimentOverview, SentimentRefreshResult, EtfRefreshResult, CalendarDays, CalendarRefreshResult, ResonanceOverview, ResonanceDayDetail, TradesResponse, DataStatus, DataSettings, JobState, StartJobRequest, StartJobResponse, PortfolioBacktestResponse, RealtimeTurnoverResponse, ScheduledTaskInfo, SupplyOverview, EtfManageRow, EtfValidateResult, EtfAddResult, EtfDeleteResult } from './types'
import { get, post, request } from './transport'

import type { V10Strategy, V10Request, V10Overview, V10Account, V10Plan, V10Bars } from './types'
export * from './strategyClient'

// ETF 因子链(交易所官方成交额)稳定数据起点: 展示范围对齐该日期, 避免无信号空白区
export const ETF_DATA_START = '2022-01-01'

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

export const fetchV10 = (signal: AbortSignal, strategy: V10Strategy) =>
  get<V10Overview>('/v10/overview?' + (strategy === 'R32-I' ? 'candidate=true' : 'leader=' + (strategy === 'R22')), 30_000, signal)
export const fetchV10Bars = (code: string, signal: AbortSignal) =>
  get<V10Bars>(`/v10/bars/${code}`, 30_000, signal)
export const estimateV10 = (body: V10Account) => post<V10Plan>('/v10/estimate', body)
export const refreshV10 = () => post<{ message: string }>('/v10/refresh', undefined, 120_000)
export const fetchV10Follow = (body: V10Request) => post<V10Overview>('/v10/follow', body, 30_000)
