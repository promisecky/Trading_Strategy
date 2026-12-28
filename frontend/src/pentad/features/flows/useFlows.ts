import { useQuery } from '@tanstack/react-query';
import type {
  FlowBucket,
  FlowCostResponse,
  FlowDailyRow,
  FlowDayDetail,
  FlowIndexCostResponse,
  FlowMeta,
  FlowOverviewResponse,
  FlowRangeStats,
} from '@pentad/api/types';
import { getJson } from '@pentad/api/client';

export function useFlowsMeta() {
  return useQuery({
    queryKey: ['flows', 'meta'],
    queryFn: () => getJson<FlowMeta>('/api/flows/meta'),
    staleTime: 60_000,
  });
}

export function useFlowsDaily(start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'daily', start, end],
    queryFn: () => getJson<{ rows: FlowDailyRow[] }>(`/api/flows/daily?start=${start}&end=${end}`),
    enabled: Boolean(start && end),
  });
}

export function useFlowDay(date: string | null) {
  return useQuery({
    queryKey: ['flows', 'day', date],
    queryFn: () => getJson<FlowDayDetail>(`/api/flows/day/${date}`),
    enabled: Boolean(date),
    staleTime: 300_000,
  });
}

export function useFlowsRange(start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'range', start, end],
    queryFn: () => getJson<FlowRangeStats>(`/api/flows/range?start=${start}&end=${end}`),
    enabled: Boolean(start && end),
  });
}

export function useFlowCost(code: string, start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'cost', code, start, end],
    queryFn: () => getJson<FlowCostResponse>(`/api/flows/cost/${code}?start=${start}&end=${end}`),
    enabled: Boolean(code && start && end),
  });
}

export function useFlowBuckets(start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'buckets', start, end],
    queryFn: () => getJson<{ rows: FlowBucket[] }>(`/api/flows/buckets?start=${start}&end=${end}`),
    enabled: Boolean(start && end),
  });
}

export function useFlowCostIndex(label: string, start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'cost-index', label, start, end],
    queryFn: () =>
      getJson<FlowIndexCostResponse>(
        `/api/flows/cost-index/${encodeURIComponent(label)}?start=${start}&end=${end}`,
      ),
    enabled: Boolean(label && start && end),
  });
}

export function useFlowOverview(start: string, end: string) {
  return useQuery({
    queryKey: ['flows', 'overview', start, end],
    queryFn: () => getJson<FlowOverviewResponse>(`/api/flows/overview?start=${start}&end=${end}`),
    enabled: Boolean(start && end),
  });
}
