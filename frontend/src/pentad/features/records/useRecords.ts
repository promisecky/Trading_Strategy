import { useQuery } from '@tanstack/react-query';
import type { RecordsStrategy } from '@pentad/api/types';
import { fetchRecordsStrategy } from './api';
import { loadRecordsOverview, RECORDS_CACHE_VERSION } from './recordsCache';

export function useRecordsOverview(start?: string | null, end?: string | null) {
  return useQuery({
    queryKey: ['records', 'overview', RECORDS_CACHE_VERSION, start ?? null, end ?? null],
    queryFn: () => loadRecordsOverview(start, end),
    staleTime: 5 * 60_000,
  });
}

export function useRecordsStrategy(
  strategy: Exclude<RecordsStrategy, 'allweather'> | null,
  start?: string | null,
  end?: string | null,
) {
  return useQuery({
    queryKey: ['records', 'strategy', strategy ?? '', start ?? null, end ?? null],
    queryFn: () => fetchRecordsStrategy(strategy as Exclude<RecordsStrategy, 'allweather'>, start, end),
    enabled: Boolean(strategy),
    staleTime: 5 * 60_000,
  });
}
