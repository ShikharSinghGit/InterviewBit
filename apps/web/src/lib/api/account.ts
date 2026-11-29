"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas, unwrap } from "./client";
import { queryKeys } from "./hooks";

export type PlanUsage = Schemas["PlanUsageOut"];
export type FeatureUsage = Schemas["FeatureUsage"];

export const accountKeys = { usage: ["me", "usage"] as const };

export function usePlanUsage() {
  return useQuery({
    queryKey: accountKeys.usage,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/usage")),
  });
}

export function useResendVerification() {
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/auth/verify-email/resend")),
  });
}

export function useVerifyEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (token: string) =>
      unwrap(await api.POST("/api/v1/auth/verify-email", { body: { token } })),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.me }),
  });
}

export function useRequestPasswordReset() {
  return useMutation({
    mutationFn: async (email: string) =>
      unwrap(await api.POST("/api/v1/auth/password-reset", { body: { email } })),
  });
}

export function useConfirmPasswordReset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { token: string; password: string }) =>
      unwrap(await api.POST("/api/v1/auth/password-reset/confirm", { body })),
    onSuccess: () => qc.clear(), // every session was revoked
  });
}

/** Human labels for quota windows. */
export const WINDOW_LABEL: Record<string, string> = {
  minute: "per minute", hour: "per hour", day: "per day", month: "this month",
};
