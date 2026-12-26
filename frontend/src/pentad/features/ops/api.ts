import { getJson, postJson } from '@pentad/api/client';
import type { OpsSchedule, OpsStatus, OpsTask, OpsTasks, OpsTriggerResponse } from './types';

export const fetchOpsStatus = () => getJson<OpsStatus>('/api/ops/status');
export const fetchOpsTasks = () => getJson<OpsTasks>('/api/ops/tasks');
export const fetchOpsTask = (id: string) => getJson<OpsTask>(`/api/ops/tasks/${encodeURIComponent(id)}`);

export const refreshCalendar = () =>
  postJson<OpsTriggerResponse>('/api/ops/calendar/refresh');

export const backfillShares = (body: { date?: string; start?: string; end?: string }) =>
  postJson<OpsTriggerResponse>('/api/ops/shares/backfill', body);

export const runRebuild = (body: {
  start?: string;
  end?: string;
  reset_allweather?: boolean;
  use_seed?: boolean;
}) => postJson<OpsTriggerResponse>('/api/ops/rebuild', body);

export const fetchOpsSchedule = () => getJson<OpsSchedule>('/api/ops/schedule');
