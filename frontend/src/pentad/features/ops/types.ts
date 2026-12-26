/** 数据运维：调度状态、数据水位与任务历史。 */

export type OpsTaskStatus = 'queued' | 'running' | 'done' | 'failed';

export interface OpsTask {
  id: string;
  task_key: string;
  task: string;
  status: OpsTaskStatus;
  started_at: string | null;
  finished_at: string | null;
  detail: string | null;
  result: unknown;
  error: string | null;
}

export interface OpsTasks {
  active: OpsTask | null;
  recent: OpsTask[];
}

export interface OpsScheduler {
  enabled: boolean;
  started: boolean;
  lock_held: boolean;
  last_snapshot_at: string | null;
  last_error: string | null;
}

export interface OpsStatus {
  server_now: string;
  watermarks: Record<string, string | null>;
  tasks: OpsTasks;
  scheduler: OpsScheduler;
}

export interface OpsTriggerResponse {
  task_id: string;
  status: string;
}

/** 定时任务页：调度计划、下一次执行、运行状态与代码落点。 */
export interface OpsScheduleTask {
  id: string | null;
  task_key: string | null;
  task: string | null;
  status: OpsTaskStatus | string | null;
  started_at: string | null;
  finished_at: string | null;
  detail: string | null;
  error: string | null;
}

export interface OpsScheduleJob {
  key: string;
  name: string;
  task_name: string;
  schedule: string;
  schedule_detail: string;
  action: string;
  tables: string[];
  python_method: string;
  python_impl: string[];
  next_run_at: string | null;
  seconds_until_next: number | null;
  cycle_seconds: number | null;
  status: string;
  active: OpsScheduleTask | null;
  active_elapsed_sec: number | null;
  last: OpsScheduleTask | null;
}

export interface OpsSchedule {
  server_now: string;
  scheduler: OpsScheduler;
  active_task: OpsScheduleTask | null;
  jobs: OpsScheduleJob[];
  task_log: string;
  scheduler_entry: string;
  retry_cooldown_sec: number;
}
