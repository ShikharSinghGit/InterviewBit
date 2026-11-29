"use client";

/**
 * Preparation kit hooks. Every edit is a list of typed operations sent with the version the
 * user was looking at (`expected_version`). If someone else (another tab) changed the kit in
 * between, the server answers 409 and we reload instead of silently overwriting.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  api,
  ApiError,
  errorMessage,
  type Kit,
  type KitOp,
  type ProposalCreate,
  unwrap,
} from "./client";

export const kitKeys = {
  current: ["kits", "current"] as const,
  versions: (id: string) => ["kits", id, "versions"] as const,
  schedule: (id: string, version: number) => ["kits", id, "schedule", version] as const,
};

export function useCurrentKit() {
  return useQuery({
    queryKey: kitKeys.current,
    queryFn: async () => unwrap(await api.GET("/api/v1/kits/current")) ?? null,
  });
}

export function useCreateKit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/kits")),
    onSuccess: () => qc.invalidateQueries({ queryKey: kitKeys.current }),
  });
}

function handleConflict(qc: ReturnType<typeof useQueryClient>, error: unknown) {
  if (error instanceof ApiError && error.status === 409) {
    toast.warning("Your kit changed elsewhere (another tab?). Reloaded the latest version.");
    void qc.invalidateQueries({ queryKey: kitKeys.current });
    return true;
  }
  toast.error(errorMessage(error));
  return false;
}

export function useKitOps() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ kit, ops }: { kit: Kit; ops: KitOp[]; optimistic?: Kit }) =>
      unwrap(await api.POST("/api/v1/kits/{kit_id}/ops", {
        params: { path: { kit_id: kit.id } },
        body: { expected_version: kit.current_version, ops },
      })),
    onMutate: ({ optimistic }) => {
      if (optimistic) qc.setQueryData(kitKeys.current, optimistic);
    },
    onSuccess: (kit) => {
      qc.setQueryData(kitKeys.current, kit);
      void qc.invalidateQueries({ queryKey: kitKeys.versions(kit.id) });
    },
    onError: (error) => {
      if (!handleConflict(qc, error)) void qc.invalidateQueries({ queryKey: kitKeys.current });
    },
  });
}

export function useApproveKit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (kit: Kit) =>
      unwrap(await api.POST("/api/v1/kits/{kit_id}/approve", {
        params: { path: { kit_id: kit.id } },
        body: { expected_version: kit.current_version },
      })),
    onSuccess: (kit) => qc.setQueryData(kitKeys.current, kit),
    onError: (error) => handleConflict(qc, error),
  });
}

export function useKitVersions(kitId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: kitKeys.versions(kitId ?? "none"),
    enabled: Boolean(kitId) && enabled,
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/kits/{kit_id}/versions", {
        params: { path: { kit_id: kitId! } },
      })),
  });
}

export function useRestoreVersion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ kit, versionNo }: { kit: Kit; versionNo: number }) =>
      unwrap(await api.POST("/api/v1/kits/{kit_id}/versions/{version_no}/restore", {
        params: { path: { kit_id: kit.id, version_no: versionNo } },
        body: { expected_version: kit.current_version },
      })),
    onSuccess: (kit) => {
      qc.setQueryData(kitKeys.current, kit);
      void qc.invalidateQueries({ queryKey: kitKeys.versions(kit.id) });
    },
    onError: (error) => handleConflict(qc, error),
  });
}

export function useSchedule(kit: Kit | null | undefined) {
  return useQuery({
    // Keyed by version: the schedule is derived from the kit, so it refetches after edits.
    queryKey: kitKeys.schedule(kit?.id ?? "none", kit?.current_version ?? 0),
    enabled: Boolean(kit && (kit.status === "draft" || kit.status === "active")),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/kits/{kit_id}/schedule", {
        params: { path: { kit_id: kit!.id } },
      })),
  });
}

// ------------------------------------------------------------------ AI proposals (M3b)

export const proposalKeys = {
  list: (kitId: string) => ["kits", kitId, "proposals"] as const,
};

export function useProposals(kitId: string | undefined) {
  return useQuery({
    queryKey: proposalKeys.list(kitId ?? "none"),
    enabled: Boolean(kitId),
    queryFn: async () =>
      unwrap(await api.GET("/api/v1/kits/{kit_id}/proposals", {
        params: { path: { kit_id: kitId! } },
      })),
  });
}

export function useCreateProposal(kitId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ProposalCreate) =>
      unwrap(await api.POST("/api/v1/kits/{kit_id}/proposals", {
        params: { path: { kit_id: kitId } }, body,
      })),
    onSuccess: () => qc.invalidateQueries({ queryKey: proposalKeys.list(kitId) }),
    onError: (error) => toast.error(errorMessage(error)),
  });
}

export function useDecideProposal(kitId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, approve, indexes }: { id: string; approve: boolean; indexes?: number[] }) =>
      unwrap(approve
        ? await api.POST("/api/v1/proposals/{proposal_id}/approve", {
          params: { path: { proposal_id: id } }, body: { change_indexes: indexes ?? null },
        })
        : await api.POST("/api/v1/proposals/{proposal_id}/reject", {
          params: { path: { proposal_id: id } },
        })),
    onSuccess: (result) => {
      if (result.kit) qc.setQueryData(kitKeys.current, result.kit as Kit);
      void qc.invalidateQueries({ queryKey: kitKeys.versions(kitId) });
    },
    onError: (error) => {
      toast.error(errorMessage(error));
      void qc.invalidateQueries({ queryKey: kitKeys.current });
    },
    onSettled: () => qc.invalidateQueries({ queryKey: proposalKeys.list(kitId) }),
  });
}
