import { useQuery } from '@tanstack/react-query';
import { fetchTodayContext, fetchTodayOverview } from './api';

/** 今日实时总览：盘中状态、宏观、策略、正式记录与换仓情况，随 60 秒快照刷新。 */
export function useTodayOverview() {
  return useQuery({
    queryKey: ['today', 'overview'],
    queryFn: fetchTodayOverview,
    refetchInterval: 60_000,
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: true,
    staleTime: 30_000,
  });
}

/** 策略依据上下文：排名快照与实时总览同为 60 秒节奏，60 秒刷新。 */
export function useTodayContext() {
  return useQuery({
    queryKey: ['today', 'context'],
    queryFn: fetchTodayContext,
    refetchInterval: 60_000,
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: true,
    staleTime: 30_000,
  });
}
