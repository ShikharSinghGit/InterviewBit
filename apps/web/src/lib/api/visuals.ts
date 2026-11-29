"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, errorMessage, unwrap } from "./client";

export const visualsKeys = {
  status: ["visuals", "status"] as const,
  topic: (topicId: string) => ["visuals", "topic", topicId] as const,
};

export const imageUrl = (imageId: string) => `/api/v1/visuals/${imageId}`;

/** Optional ComfyUI/SDXL image generation: off unless the server sets IMAGE_PROVIDER. */
export function useVisualsStatus() {
  return useQuery({
    queryKey: visualsKeys.status,
    queryFn: async () => unwrap(await api.GET("/api/v1/visuals/status")),
    staleTime: 5 * 60_000,
  });
}

export function useTopicIllustrations(topicId: string, enabled: boolean) {
  return useQuery({
    queryKey: visualsKeys.topic(topicId),
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/kit/topics/{topic_id}/illustrations", {
      params: { path: { topic_id: topicId } },
    })),
  });
}

export function useRequestIllustration(topicId: string) {
  return useMutation({
    mutationFn: async () => unwrap(await api.POST("/api/v1/kit/topics/{topic_id}/illustrations", {
      params: { path: { topic_id: topicId } },
    })),
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useDeleteIllustration(topicId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (imageId: string) => unwrap(await api.DELETE("/api/v1/visuals/{image_id}", {
      params: { path: { image_id: imageId } },
    })),
    onSuccess: () => qc.invalidateQueries({ queryKey: visualsKeys.topic(topicId) }),
    onError: (e) => toast.error(errorMessage(e)),
  });
}
