"use client";

import { synthesize } from "./api";

/** Plays TTS audio; a newer request (or stop/barge-in) cancels the current one. */
export class SpeechPlayer {
  private audio: HTMLAudioElement | null = null;
  private url: string | null = null;
  private token = 0;

  constructor(private readonly onStateChange: (speaking: boolean) => void = () => {}) {}

  private finish: (() => void) | null = null;

  async speak(text: string, opts: { lang?: "en-us" | "hi" } = {}): Promise<void> {
    const token = ++this.token;
    this.stop(false);
    const blob = await synthesize(text, opts);
    if (token !== this.token) return; // superseded while synthesising
    this.url = URL.createObjectURL(blob);
    const audio = new Audio(this.url);
    this.audio = audio;
    this.onStateChange(true);
    await new Promise<void>((resolve) => {
      let settled = false;
      // Settles exactly once: on natural end, error, or stop() (barge-in / supersede).
      const done = () => {
        if (settled) return;
        settled = true;
        this.finish = null;
        this.onStateChange(false);
        resolve();
      };
      this.finish = done;
      audio.onended = done;
      audio.onerror = done;
      void audio.play().catch(done);
    });
  }

  stop(bump = true): void {
    if (bump) this.token++;
    if (this.audio) {
      this.audio.pause();
      this.audio = null;
    }
    this.finish?.();
    if (this.url) {
      URL.revokeObjectURL(this.url);
      this.url = null;
    }
  }
}
