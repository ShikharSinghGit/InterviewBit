"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, errorMessage, type Schemas, unwrap } from "./client";

export type AdminOverview = Schemas["Overview"];
export type AdminUser = Schemas["AdminUserOut"];
export type AdminUserDetail = Schemas["AdminUserDetail"];
export type AdminAudit = Schemas["AuditOut"];

export const adminKeys = {
  overview: (days: number) => ["admin", "overview", days] as const,
  providers: ["admin", "providers"] as const,
  users: (q: string, plan: string, status: string, offset: number) =>
    ["admin", "users", q, plan, status, offset] as const,
  user: (id: string) => ["admin", "user", id] as const,
  audit: ["admin", "audit"] as const,
  plans: ["admin", "plans"] as const,
};

export function useAdminOverview(days: number) {
  return useQuery({
    queryKey: adminKeys.overview(days),
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/overview", { params: { query: { days } } })),
    placeholderData: keepPreviousData,
  });
}

export function useAdminProviders() {
  return useQuery({
    queryKey: adminKeys.providers,
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/providers")),
  });
}

export function useAdminUsers(q: string, plan: string, status: string, offset: number) {
  return useQuery({
    queryKey: adminKeys.users(q, plan, status, offset),
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/users", {
      params: { query: {
        q: q || undefined, plan: plan || undefined,
        status: (status || undefined) as "active" | "suspended" | undefined, limit: 25, offset,
      } },
    })),
    placeholderData: keepPreviousData,
  });
}

export function useAdminUser(id: string | null) {
  return useQuery({
    queryKey: adminKeys.user(id ?? "none"),
    enabled: Boolean(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/users/{user_id}", {
      params: { path: { user_id: id! } },
    })),
  });
}

export function useAdminAudit() {
  return useQuery({
    queryKey: adminKeys.audit,
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/audit", { params: { query: { limit: 100 } } })),
  });
}

export function useAdminPlans() {
  return useQuery({
    queryKey: adminKeys.plans,
    queryFn: async () => unwrap(await api.GET("/api/v1/admin/plans")),
    staleTime: Infinity,
  });
}

type Action =
  | { kind: "plan"; plan: string; reason: string }
  | { kind: "suspend" | "reactivate"; reason: string }
  | { kind: "override"; feature: string; window: "minute" | "hour" | "day" | "month"; limit: number | null; reason: string }
  | { kind: "clear"; feature: string; window: "minute" | "hour" | "day" | "month"; reason: string };

/** Every admin change needs a reason; the server writes it to the audit log. */
export function useAdminAction(userId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (a: Action) => {
      const path = { user_id: userId };
      switch (a.kind) {
        case "plan":
          return unwrap(await api.PUT("/api/v1/admin/users/{user_id}/plan", { params: { path }, body: { plan: a.plan, reason: a.reason } }));
        case "suspend":
          return unwrap(await api.POST("/api/v1/admin/users/{user_id}/suspend", { params: { path }, body: { reason: a.reason } }));
        case "reactivate":
          return unwrap(await api.POST("/api/v1/admin/users/{user_id}/reactivate", { params: { path }, body: { reason: a.reason } }));
        case "override":
          return unwrap(await api.PUT("/api/v1/admin/users/{user_id}/overrides", { params: { path },
            body: { feature: a.feature, window: a.window, limit: a.limit, reason: a.reason } }));
        case "clear":
          return unwrap(await api.POST("/api/v1/admin/users/{user_id}/overrides/clear", { params: { path },
            body: { feature: a.feature, window: a.window, reason: a.reason } }));
      }
    },
    onSuccess: (detail) => {
      qc.setQueryData(adminKeys.user(userId), detail);
      void qc.invalidateQueries({ queryKey: ["admin", "users"] });
      void qc.invalidateQueries({ queryKey: adminKeys.audit });
      toast.success("Saved and recorded in the audit log");
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
}
