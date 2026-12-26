import { getJson } from '@pentad/api/client';
import type { TodayContext, TodayOverview } from '@pentad/api/types/today';

/** 今日页两个只读接口：实时总览与策略依据上下文，均为 60 秒快照节奏。 */
export const fetchTodayOverview = () => getJson<TodayOverview>('/api/today');

export const fetchTodayContext = () => getJson<TodayContext>('/api/today/context');
