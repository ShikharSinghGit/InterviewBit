import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SpeechPlayer } from "./player";
import { encodeWav } from "./wav";

// ---------------------------------------------------------------- WAV contract

describe("encodeWav", () => {
  it("writes a 16 kHz mono PCM16 WAV the server accepts", async () => {
    const blob = encodeWav(new Float32Array([0, 0.5, -0.5, 2]));
    const view = new DataView(await blob.arrayBuffer());
    const text = (o: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(o + i)));
    expect(text(0)).toBe("RIFF");
    expect(text(8)).toBe("WAVE");
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16000);
    expect(view.getUint16(34, true)).toBe(16); // bits
    expect(view.getUint32(40, true)).toBe(8); // 4 samples * 2 bytes
    expect(view.getInt16(46, true)).toBe(Math.floor(0.5 * 0x7fff));
    expect(view.getInt16(50, true)).toBe(0x7fff); // clipped
  });
});

// ---------------------------------------------------------------- player

class FakeAudio {
  static instances: FakeAudio[] = [];
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onpause: (() => void) | null = null;
  paused = false;
  constructor(public src: string) { FakeAudio.instances.push(this); }
  play() { return Promise.resolve(); }
  pause() { this.paused = true; this.onpause?.(); }
}

describe("SpeechPlayer", () => {
  beforeEach(() => {
    FakeAudio.instances = [];
    vi.stubGlobal("Audio", FakeAudio);
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(new Blob(["RIFF"]), { status: 200, headers: { "content-type": "audio/wav" } }));
  });
  afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

  it("reports speaking state and stops on demand (barge-in)", async () => {
    const states: boolean[] = [];
    const player = new SpeechPlayer((s) => states.push(s));
    const done = player.speak("Hello");
    await waitFor(() => expect(FakeAudio.instances).toHaveLength(1));
    player.stop();
    await done;
    expect(FakeAudio.instances[0].paused).toBe(true);
    expect(states).toEqual([true, false]);
  });

  it("a newer request supersedes an older one", async () => {
    const player = new SpeechPlayer();
    void player.speak("first");
    void player.speak("second");
    await waitFor(() => expect(FakeAudio.instances.length).toBeGreaterThan(0));
    await new Promise((r) => setTimeout(r, 10));
    expect(FakeAudio.instances).toHaveLength(1); // only the latest is played
    const body = JSON.parse((vi.mocked(fetch).mock.calls.at(-1)![1] as RequestInit).body as string);
    expect(body.text).toBe("second");
  });
});

