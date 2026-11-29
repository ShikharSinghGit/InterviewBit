"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, errorMessage, unwrap } from "./client";

export type ProgressFilters = { skill_id?: string; date_from?: string; date_to?: string };

export const progressKeys = {
  dashboard: (f: ProgressFilters) => ["progress", "dashboard", f] as const,
  reports: ["progress", "reports"] as const,
};

export function useProgress(filters: ProgressFilters = {}) {
  return useQuery({
    queryKey: progressKeys.dashboard(filters),
    queryFn: async () => unwrap(await api.GET("/api/v1/progress/dashboard", {
      params: { query: { skill_id: filters.skill_id, date_from: filters.date_from, date_to: filters.date_to } },
    })),
    retry: false,
  });
}

export function useReadinessReports() {
  return useQuery({
    queryKey: progressKeys.reports,
    queryFn: async () => unwrap(await api.GET("/api/v1/progress/readiness-reports")),
  });
}

export function useCreateReadinessReport() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/progress/readiness-reports")),
    onSuccess: () => qc.invalidateQueries({ queryKey: progressKeys.reports }),
    onError: (e) => toast.error(errorMessage(e)),
  });
}
