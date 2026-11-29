"use client";

/**
 * TanStack Query hooks: the only way components talk to the backend.
 * Query keys are centralised so mutations can invalidate precisely.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import {
  api,
  ApiError,
  type GoalInput,
  type Job,
  unwrap,
  uploadResume,
} from "./client";

export const queryKeys = {
  me: ["auth", "me"] as const,
  aiHealth: ["ai", "health"] as const,
  job: (id: string) => ["jobs", id] as const,
  resumes: ["resumes"] as const,
  analysis: (resumeId: string) => ["resumes", resumeId, "analysis"] as const,
  goal: ["goals", "active"] as const,
};

// ------------------------------------------------------------------ auth

export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: async () => unwrap(await api.GET("/api/v1/auth/me")),
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
    staleTime: 60_000,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { email: string; password: string }) =>
      unwrap(await api.POST("/api/v1/auth/login", { body })),
    onSuccess: (me) => qc.setQueryData(queryKeys.me, me),
  });
}

export function useRegister() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { email: string; password: string; display_name: string }) =>
      unwrap(await api.POST("/api/v1/auth/register", { body })),
    onSuccess: (me) => qc.setQueryData(queryKeys.me, me),
  });
}

export function useLogout(everywhere = false) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      unwrap(
        everywhere
          ? await api.POST("/api/v1/auth/logout-all")
          : await api.POST("/api/v1/auth/logout"),
      ),
    onSettled: () => qc.clear(), // drop every cached private query
  });
}

export function useDeleteAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (password: string) =>
      unwrap(await api.DELETE("/api/v1/me", { body: { password } })),
    onSuccess: () => qc.clear(),
  });
}

// ------------------------------------------------------------------ AI / system

export function useAIHealth() {
  return useQuery({
    queryKey: queryKeys.aiHealth,
    queryFn: async () => unwrap(await api.GET("/api/v1/ai/health")),
    staleTime: 15_000,
  });
}

export function useStartAICheck() {
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/system/ai-check")),
  });
}

// ------------------------------------------------------------------ jobs

const TERMINAL = new Set(["succeeded", "failed"]);

/**
 * Live job state. Primary transport is Server-Sent Events (`EventSource`, same-origin, so the
 * session cookie is sent). If SSE fails (e.g. a proxy buffers it), we fall back to polling.
 */
export function useJob(jobId: string | null) {
  const qc = useQueryClient();
  const [sseFailed, setSseFailed] = useState(false);

  const query = useQuery({
    queryKey: queryKeys.job(jobId ?? "none"),
    enabled: Boolean(jobId),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: jobId! } } })),
    refetchInterval: (q) =>
      sseFailed && q.state.data && !TERMINAL.has(q.state.data.status) ? 1500 : false,
  });

  useEffect(() => {
    if (!jobId) return;
    const source = new EventSource(`/api/v1/jobs/${jobId}/events`);
    source.addEventListener("job", (event) => {
      const job = JSON.parse((event as MessageEvent<string>).data) as Job;
      qc.setQueryData(queryKeys.job(jobId), job);
      if (TERMINAL.has(job.status)) source.close();
    });
    source.onerror = () => {
      const current = qc.getQueryData<Job>(queryKeys.job(jobId));
      if (!current || !TERMINAL.has(current.status)) setSseFailed(true);
      source.close();
    };
    return () => source.close();
  }, [jobId, qc]);

  return query;
}

// ------------------------------------------------------------------ resumes

export function useResumes() {
  return useQuery({
    queryKey: queryKeys.resumes,
    queryFn: async () => unwrap(await api.GET("/api/v1/resumes")),
  });
}

export function useAnalysis(resumeId: string | null | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.analysis(resumeId ?? "none"),
    enabled: Boolean(resumeId) && enabled,
    queryFn: async () =>
      unwrap(
        await api.GET("/api/v1/resumes/{resume_id}/analysis", {
          params: { path: { resume_id: resumeId! } },
        }),
      ),
    staleTime: 5 * 60_000,
  });
}

export function useUploadResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: uploadResume,
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.resumes }),
  });
}

export function useReanalyze() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (resumeId: string) =>
      unwrap(
        await api.POST("/api/v1/resumes/{resume_id}/analyze", {
          params: { path: { resume_id: resumeId } },
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.resumes }),
  });
}

export function useDeleteResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (resumeId: string) =>
      unwrap(
        await api.DELETE("/api/v1/resumes/{resume_id}", {
          params: { path: { resume_id: resumeId } },
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.resumes }),
  });
}

// ------------------------------------------------------------------ goals

export function useActiveGoal() {
  return useQuery({
    queryKey: queryKeys.goal,
    queryFn: async () => unwrap(await api.GET("/api/v1/goals/active")) ?? null,
  });
}

export function useSaveGoal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: GoalInput) =>
      unwrap(await api.PUT("/api/v1/goals/active", { body })),
    onSuccess: (goal) => qc.setQueryData(queryKeys.goal, goal),
  });
}
