import { useQuery } from '@tanstack/react-query';
import { fetchCalendarMeta, fetchCalendarMonth, fetchCalendarYear } from '@pentad/api/client';

export function useCalendarMeta() {
  return useQuery({
    queryKey: ['calendar', 'meta'],
    queryFn: fetchCalendarMeta,
    staleTime: 300_000,
  });
}

export function useCalendarMonth(month: string, enabled = true) {
  return useQuery({
    queryKey: ['calendar', 'month', month],
    queryFn: () => fetchCalendarMonth(month),
    enabled,
    placeholderData: (previous) => previous,
  });
}

export function useCalendarYear(year: string, enabled = true) {
  return useQuery({
    queryKey: ['calendar', 'year', year],
    queryFn: () => fetchCalendarYear(year),
    enabled,
    placeholderData: (previous) => previous,
  });
}
