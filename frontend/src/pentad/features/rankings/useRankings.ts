import { useQuery } from '@tanstack/react-query';
import { fetchRankingFactors, fetchRankingMeta, fetchRankingPage, fetchRankingRuns } from '@pentad/api/client';
import type { RankingStrategy } from '@pentad/api/types';

/** 运维 · 每日排名：只读 ranking_daily 事实；页面不触发排名重算。 */
export function useRankingMeta(strategy: RankingStrategy) {
  return useQuery({
    queryKey: ['rankings', 'meta', strategy],
    queryFn: () => fetchRankingMeta(strategy),
    staleTime: 300_000,
  });
}

export function useRankingPage(params: {
  strategy: RankingStrategy;
  date?: string | null;
  page: number;
  pageSize: number;
  q?: string;
}) {
  return useQuery({
    queryKey: [
      'rankings',
      'page',
      params.strategy,
      params.date ?? '',
      params.page,
      params.pageSize,
      params.q ?? '',
    ],
    queryFn: () => fetchRankingPage(params),
    placeholderData: (previous) => previous,
  });
}


export function useRankingRuns(params: {
  strategy: RankingStrategy;
  page: number;
  pageSize: number;
  status?: string | null;
}) {
  return useQuery({
    queryKey: ['rankings', 'runs', params.strategy, params.page, params.pageSize, params.status ?? ''],
    queryFn: () => fetchRankingRuns(params),
    placeholderData: (previous) => previous,
  });
}


/** 当日因子明细（读模型缓存）；进入详情即预取，展开行不用再等全市场重算。 */
export function useRankingFactors(strategy: RankingStrategy, date: string) {
  return useQuery({
    queryKey: ['rankings', 'factors', strategy, date],
    queryFn: () => fetchRankingFactors(strategy, date),
    enabled: Boolean(date),
    staleTime: 300_000,
  });
}
