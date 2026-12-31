import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  cancelSyncJob,
  getSyncJob,
  listSyncJobs,
  resumeSyncJob,
  submitSyncJob,
  type SyncJobResponse,
  type SyncJobSubmitRequest,
} from "./client";

const ACTIVE_STATUSES = new Set(["queued", "running"]);

function isActive(job: { status: string }): boolean {
  return ACTIVE_STATUSES.has(job.status);
}

async function refreshSyncQueries(queryClient: ReturnType<typeof useQueryClient>): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["sync"] }),
    queryClient.invalidateQueries({ queryKey: ["health"] }),
  ]);
}

export function useSyncJobs() {
  return useQuery({
    queryKey: ["sync", "jobs"],
    queryFn: ({ signal }) => listSyncJobs(50, undefined, signal),
    retry: false,
    refetchInterval: (query) => query.state.data?.items.some(isActive) ? 2_000 : false,
    refetchIntervalInBackground: false,
  });
}

export function useSyncJob(jobId: number | null) {
  return useQuery({
    queryKey: ["sync", "jobs", jobId],
    queryFn: ({ signal }) => getSyncJob(jobId as number, signal),
    enabled: jobId !== null,
    retry: false,
    refetchInterval: (query) => query.state.data && isActive(query.state.data) ? 1_500 : false,
    refetchIntervalInBackground: false,
  });
}

function useJobMutation(
  mutationFn: (jobId: number) => Promise<SyncJobResponse>,
) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: async (job) => {
      queryClient.setQueryData(["sync", "jobs", job.id], job);
      await refreshSyncQueries(queryClient);
    },
  });
}

export function useSubmitSyncJob() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: SyncJobSubmitRequest) => submitSyncJob(payload),
    onSuccess: async (job) => {
      queryClient.setQueryData(["sync", "jobs", job.id], job);
      await refreshSyncQueries(queryClient);
    },
  });
}

export function useCancelSyncJob() {
  return useJobMutation(cancelSyncJob);
}

export function useResumeSyncJob() {
  return useJobMutation(resumeSyncJob);
}
