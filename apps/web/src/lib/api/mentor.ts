"use client";

/**
 * Mentor chat client. Replies stream as Server-Sent Events over a POST request, so we use
 * fetch + a stream reader (the browser's EventSource only supports GET).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  type AIPreferencesInput,
  api,
  ApiError,
  CSRF_COOKIE,
  CSRF_HEADER,
  errorMessage,
  readCookie,
  type Schemas,
  unwrap,
} from "./client";

export const mentorKeys = {
  list: ["mentor", "conversations"] as const,
  conversation: (id: string) => ["mentor", "conversations", id] as const,
  prefs: ["ai", "preferences"] as const,
  usage: ["ai", "usage"] as const,
};

export type StreamEvent =
  | { event: "user"; data: { id: string } }
  | { event: "token"; data: { text: string } }
  | { event: "done"; data: { id: string; provider: string | null; model: string | null } }
  | { event: "error"; data: { id: string; detail: string } };

/** Incremental SSE parser: feed it decoded text chunks, get complete events back. */
export function createSSEParser() {
  let buffer = "";
  return (chunk: string): StreamEvent[] => {
    buffer += chunk;
    const events: StreamEvent[] = [];
    let index: number;
    while ((index = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, index);
      buffer = buffer.slice(index + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) events.push({ event, data: JSON.parse(data) } as StreamEvent);
    }
    return events;
  };
}

export type MentorAttachment = Schemas["AttachmentOut"];

export const attachmentUrl = (conversationId: string, attachmentId: string) =>
  `/api/v1/mentor/conversations/${conversationId}/attachments/${attachmentId}`;

export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];
export const IMAGE_MAX_BYTES = 8 * 1024 * 1024;

/** Upload an image to ask about in the next message (server re-encodes and strips metadata). */
export async function uploadMentorImage(conversationId: string, file: Blob): Promise<MentorAttachment> {
  const form = new FormData();
  form.append("file", file, file instanceof File ? file.name : "image.png");
  const headers = new Headers();
  const csrf = readCookie(CSRF_COOKIE);
  if (csrf) headers.set(CSRF_HEADER, csrf);
  const response = await globalThis.fetch(`/api/v1/mentor/conversations/${conversationId}/attachments`, {
    method: "POST", body: form, headers, credentials: "same-origin",
  });
  const body = await response.json().catch(() => undefined);
  return unwrap<MentorAttachment>({ data: body, error: body, response });
}

export async function streamMentorReply(
  conversationId: string, content: string, onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal, imageId?: string | null,
): Promise<void> {
  const headers = new Headers({ "Content-Type": "application/json" });
  const csrf = readCookie(CSRF_COOKIE);
  if (csrf) headers.set(CSRF_HEADER, csrf);
  const response = await globalThis.fetch(`/api/v1/mentor/conversations/${conversationId}/messages`, {
    method: "POST", headers, body: JSON.stringify(imageId ? { content, image_id: imageId } : { content }), credentials: "same-origin", signal,
  });
  if (!response.ok || !response.body) {
    const body = await response.json().catch(() => undefined);
    unwrap({ data: undefined, error: body, response });  // throws ApiError
    return;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parse = createSSEParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    for (const event of parse(decoder.decode(value, { stream: true }))) onEvent(event);
  }
}

export function useConversations() {
  return useQuery({
    queryKey: mentorKeys.list,
    queryFn: async () => unwrap(await api.GET("/api/v1/mentor/conversations")),
  });
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: mentorKeys.conversation(id ?? "none"),
    enabled: Boolean(id),
    queryFn: async () => unwrap(await api.GET("/api/v1/mentor/conversations/{conversation_id}", {
      params: { path: { conversation_id: id! } },
    })),
  });
}

export function useCreateConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { topic_id?: string | null; title?: string | null }) =>
      unwrap(await api.POST("/api/v1/mentor/conversations", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: mentorKeys.list }),
    onError: (e) => toast.error(errorMessage(e)),
  });
}

export function useDeleteConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) =>
      unwrap(await api.DELETE("/api/v1/mentor/conversations/{conversation_id}", {
        params: { path: { conversation_id: id } },
      })),
    onSuccess: () => qc.invalidateQueries({ queryKey: mentorKeys.list }),
  });
}

export function useAIPreferences() {
  return useQuery({
    queryKey: mentorKeys.prefs,
    queryFn: async () => unwrap(await api.GET("/api/v1/me/ai-preferences")),
  });
}

export function useSaveAIPreferences() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AIPreferencesInput) =>
      unwrap(await api.PUT("/api/v1/me/ai-preferences", { body })),
    onSuccess: (prefs) => qc.setQueryData(mentorKeys.prefs, prefs),
    onError: (e) => toast.error(e instanceof ApiError ? e.message : errorMessage(e)),
  });
}

export function useAIUsage() {
  return useQuery({
    queryKey: mentorKeys.usage,
    queryFn: async () => unwrap(await api.GET("/api/v1/ai/usage")),
  });
}
