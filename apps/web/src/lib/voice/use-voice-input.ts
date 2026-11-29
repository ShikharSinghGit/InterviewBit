"use client";

/**
 * Hands-free voice input: Silero VAD (in the browser, self-hosted assets) detects speech;
 * each finished segment is sent as 16 kHz WAV for transcription and appended to a draft that
 * the user reviews before sending. Nothing is uploaded while you're silent.
 *
 * - Generous end-of-speech wait (`pauseMs`, default 1.6 s) so thinking pauses don't cut you off.
 * - `onSpeechStart` lets callers stop TTS playback (barge-in).
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage } from "@/lib/api/client";

import { transcribeAudio, type VoiceLanguage } from "./api";
import { encodeWav } from "./wav";

export type VoiceInputState = "idle" | "loading" | "listening" | "hearing" | "transcribing" | "error";

type MicVADLike = { start: () => Promise<void> | void; pause: () => Promise<void> | void;
  destroy: () => Promise<void> | void };

export function useVoiceInput(opts: {
  language: VoiceLanguage;
  sessionId?: string;
  pauseMs?: number;
  onText: (text: string) => void;
  onSpeechStart?: () => void;
}) {
  const [state, setState] = useState<VoiceInputState>("idle");
  const [error, setError] = useState<string | null>(null);
  const vadRef = useRef<MicVADLike | null>(null);
  const pending = useRef(0);
  const optsRef = useRef(opts);
  useEffect(() => { optsRef.current = opts; });

  const handleSegment = useCallback(async (audio: Float32Array) => {
    pending.current += 1;
    setState("transcribing");
    try {
      const { language, sessionId, onText } = optsRef.current;
      const result = await transcribeAudio(encodeWav(audio), { language, sessionId });
      if (result.text.trim()) onText(result.text.trim());
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      pending.current -= 1;
      setState(vadRef.current ? "listening" : "idle");
    }
  }, []);

  const start = useCallback(async () => {
    setError(null);
    if (vadRef.current) {
      await vadRef.current.start();
      setState("listening");
      return;
    }
    setState("loading");
    try {
      const { MicVAD } = await import("@ricky0123/vad-web");
      const vad = await MicVAD.new({
        // Single-threaded WASM: works without cross-origin isolation headers.
        ortConfig: (ort) => { ort.env.wasm.numThreads = 1; },
        model: "v5",
        baseAssetPath: "/vad/",
        onnxWASMBasePath: "/vad/",
        redemptionMs: optsRef.current.pauseMs ?? 1600,
        minSpeechMs: 400,
        submitUserSpeechOnPause: true,
        onSpeechStart: () => { setState("hearing"); optsRef.current.onSpeechStart?.(); },
        onVADMisfire: () => setState("listening"),
        onSpeechEnd: (audio: Float32Array) => { void handleSegment(audio); },
      });
      vadRef.current = vad;
      await vad.start();
      setState("listening");
    } catch (e) {
      setState("error");
      setError(e instanceof DOMException && e.name === "NotAllowedError"
        ? "Microphone permission was denied." : `Voice input unavailable: ${errorMessage(e)}`);
    }
  }, [handleSegment]);

  /** Stops listening; any speech in progress is submitted (submitUserSpeechOnPause). */
  const stop = useCallback(async () => {
    await vadRef.current?.pause();
    if (pending.current === 0) setState("idle");
  }, []);

  useEffect(() => () => { void vadRef.current?.destroy(); vadRef.current = null; }, []);

  return { state, error, start, stop, listening: state === "listening" || state === "hearing" };
}
