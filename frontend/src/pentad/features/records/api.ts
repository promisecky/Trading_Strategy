import { getJson } from '@pentad/api/client';
import type { RecordsOverview, RecordsStrategy } from '@pentad/api/types';

/** 记录页区间走势：只读全天候状态序列。 */
export const fetchRecordsOverview = (start?: string | null, end?: string | null) => {
  const search = new URLSearchParams();
  if (start) search.set('start', start);
  if (end) search.set('end', end);
  const suffix = search.toString();
  // 全历史首次冷加载约 730KB gzip，移动网络下给足 60 秒。
  return getJson<RecordsOverview>(`/api/records/overview${suffix ? `?${suffix}` : ''}`, 60_000);
};

/** 伴生策略区间序列：供换仓区间 Tab 与日度弹窗使用。 */
export const fetchRecordsStrategy = (
  strategy: Exclude<RecordsStrategy, 'allweather'>,
  start?: string | null,
  end?: string | null,
) => {
  const search = new URLSearchParams();
  if (start) search.set('start', start);
  if (end) search.set('end', end);
  const suffix = search.toString();
  return getJson<RecordsOverview>(
    `/api/records/strategies/${strategy}${suffix ? `?${suffix}` : ''}`,
    60_000,
  );
};
