"use client";

import { useQuery } from "@tanstack/react-query";

import { api, CSRF_COOKIE, CSRF_HEADER, readCookie, type Schemas, unwrap } from "@/lib/api/client";

export type VoiceStatus = Schemas["VoiceStatusOut"];
export type TranscriptResult = Schemas["TranscriptOut"];
export type VoiceLanguage = "en" | "hi" | "auto";

function csrfHeaders(): Headers {
  const headers = new Headers();
  const token = readCookie(CSRF_COOKIE);
  if (token) headers.set(CSRF_HEADER, token);
  return headers;
}

export async function transcribeAudio(wav: Blob, opts: { language: VoiceLanguage; sessionId?: string }
): Promise<TranscriptResult> {
  const form = new FormData();
  form.append("audio", wav, "answer.wav");
  form.append("language", opts.language);
  if (opts.sessionId) form.append("session_id", opts.sessionId);
  const response = await globalThis.fetch("/api/v1/voice/transcribe", {
    method: "POST", body: form, headers: csrfHeaders(), credentials: "same-origin",
  });
  const body = await response.json().catch(() => undefined);
  return unwrap<TranscriptResult>({ data: body, error: body, response });
}

export async function synthesize(text: string, opts: { lang?: "en-us" | "hi"; voice?: string } = {}
): Promise<Blob> {
  const headers = csrfHeaders();
  headers.set("Content-Type", "application/json");
  const response = await globalThis.fetch("/api/v1/voice/speak", {
    method: "POST", headers, credentials: "same-origin",
    body: JSON.stringify({ text, lang: opts.lang ?? "en-us", voice: opts.voice }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => undefined);
    unwrap({ data: undefined, error: body, response });
  }
  return response.blob();
}

export function useVoiceStatus(enabled = true) {
  return useQuery({
    queryKey: ["voice", "status"],
    enabled,
    queryFn: async () => unwrap(await api.GET("/api/v1/voice/status")),
    staleTime: 60_000,
  });
}
