import { useQuery } from '@tanstack/react-query';
import { fetchAllWeatherDay, fetchAllWeatherDays, fetchAllWeatherRebalances } from '@pentad/api/client';

export function useAllWeatherDays(params: {
  page: number;
  pageSize: number;
  status?: string | null;
}) {
  return useQuery({
    queryKey: ['allweather', 'days', params.page, params.pageSize, params.status ?? ''],
    queryFn: () => fetchAllWeatherDays(params),
    placeholderData: (previous) => previous,
  });
}

export function useAllWeatherDay(date: string | null, strategy?: string | null) {
  return useQuery({
    queryKey: ['allweather', 'day', date ?? '', strategy ?? 'allweather'],
    queryFn: () => fetchAllWeatherDay(date as string, strategy),
    enabled: Boolean(date),
  });
}

/** 某自然月的实际换仓事件（月历翻月按需加载，React Query 缓存）。 */
export function useRebalanceEvents(month: string, enabled = true) {
  const [year, mon] = month.split('-').map(Number);
  const start = `${month}-01`;
  const lastDay = new Date(year, mon, 0).getDate();
  const end = `${month}-${String(lastDay).padStart(2, '0')}`;
  return useQuery({
    queryKey: ['allweather', 'rebalances', month],
    queryFn: () => fetchAllWeatherRebalances(start, end),
    enabled: enabled && Boolean(year) && Boolean(mon),
    staleTime: 5 * 60_000,
  });
}
