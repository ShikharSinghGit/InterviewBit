"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, errorMessage, type InterviewStart, unwrap } from "./client";

export const practiceKeys = {
  next: (topicId: string | null, nonce: number) => ["practice", "next", topicId, nonce] as const,
  attempt: (id: string) => ["practice", "attempt", id] as const,
  history: (topicId: string | null) => ["practice", "history", topicId] as const,
  interviews: ["interviews"] as const,
  interview: (id: string) => ["interviews", id] as const,
};

export function useNextQuestion(topicId: string | null, nonce: number, exclude?: string) {
  return useQuery({
    queryKey: practiceKeys.next(topicId, nonce),
    queryFn: async () => unwrap(await api.GET("/api/v1/practice/next", {
      params: { query: { topic_id: topicId ?? undefined, exclude: exclude ?? undefined } },
    })),
    retry: false,
    staleTime: Infinity,
  });
}

export function useSubmitAnswer() {
  return useMutation({
    mutationFn: async (body: { question_id: string; answer: string; answer_seconds?: number }) =>
      unwrap(await api.POST("/api/v1/practice/attempts", { body })),
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useAttempt(id: string | null) {
  return useQuery({
    queryKey: practiceKeys.attempt(id ?? "none"),
    enabled: Boolean(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/practice/attempts/{attempt_id}", {
      params: { path: { attempt_id: id! } },
    })),
  });
}

export function useAttemptHistory(topicId: string | null) {
  return useQuery({
    queryKey: practiceKeys.history(topicId),
    queryFn: async () => unwrap(await api.GET("/api/v1/practice/attempts", {
      params: { query: { topic_id: topicId ?? undefined, limit: 10 } },
    })),
  });
}

export function useInterviews() {
  return useQuery({
    queryKey: practiceKeys.interviews,
    queryFn: async () => unwrap(await api.GET("/api/v1/interviews")),
  });
}

export function useInterview(id: string | null) {
  return useQuery({
    queryKey: practiceKeys.interview(id ?? "none"),
    enabled: Boolean(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/interviews/{session_id}", {
      params: { path: { session_id: id! } },
    })),
  });
}

export function useStartInterview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: InterviewStart) => unwrap(await api.POST("/api/v1/interviews", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: practiceKeys.interviews }),
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useRespond(sessionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { action: "answer" | "clarify" | "skip" | "end"; text?: string }) =>
      unwrap(await api.POST("/api/v1/interviews/{session_id}/respond", {
        params: { path: { session_id: sessionId } }, body: { action: body.action, text: body.text ?? "" },
      })),
    onSuccess: () => qc.invalidateQueries({ queryKey: practiceKeys.interview(sessionId) }),
    onError: (e) => toast.error(errorMessage(e)),
  });
}
