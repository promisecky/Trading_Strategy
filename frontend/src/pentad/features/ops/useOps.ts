import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { fetchOpsSchedule, fetchOpsStatus, fetchOpsTasks } from './api';

export function useOpsStatus() {
  return useQuery({
    queryKey: ['ops', 'status'],
    queryFn: fetchOpsStatus,
    refetchInterval: 5000,
  });
}

export function useOpsTasks() {
  return useQuery({
    queryKey: ['ops', 'tasks'],
    queryFn: fetchOpsTasks,
    refetchInterval: 5000,
  });
}

/** 提交手动任务后刷新状态；长任务本身由后端 TaskRunner 执行。 */
export function useRunOpsTask<TBody>(fn: (body: TBody) => Promise<{ task_id: string; status: string }>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['ops'] });
    },
  });
}

export function useOpsSchedule() {
  return useQuery({
    queryKey: ['ops', 'schedule'],
    queryFn: fetchOpsSchedule,
    refetchInterval: 5000,
  });
}
