"use client";

import { Loader2, Mic, MicOff, Repeat2, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { VoiceLanguage } from "@/lib/voice/api";
import { SpeechPlayer } from "@/lib/voice/player";
import { type VoiceInputState, useVoiceInput } from "@/lib/voice/use-voice-input";

const STATE_LABEL: Record<VoiceInputState, string> = {
  idle: "Microphone off", loading: "Starting microphone…", listening: "Listening…",
  hearing: "Hearing you…", transcribing: "Transcribing…", error: "Microphone error",
};

/**
 * Voice layer for a mock interview: reads interviewer turns aloud, listens hands-free, and
 * appends transcribed speech to the editable answer draft (sent only when you choose).
 */
export function VoicePanel({ sessionId, language, interviewerText, waiting, onTranscript }: {
  sessionId: string;
  language: VoiceLanguage;
  interviewerText: { key: string; text: string } | null;
  waiting: boolean;
  onTranscript: (text: string) => void;
}) {
  const [speaking, setSpeaking] = useState(false);
  const [player] = useState(() => new SpeechPlayer(setSpeaking));
  const [muted, setMuted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const lastSpoken = useRef<string | null>(null);
  const voice = useVoiceInput({
    language, sessionId, onText: onTranscript,
    onSpeechStart: () => player.stop(), // barge-in: talking over the interviewer stops playback
  });
  const { listening, start, stop } = voice;

  useEffect(() => () => player.stop(), [player]);

  // Read each new interviewer turn aloud once; resume listening afterwards.
  useEffect(() => {
    if (!interviewerText || muted || lastSpoken.current === interviewerText.key) return;
    lastSpoken.current = interviewerText.key;
    setError(null);
    void player.speak(interviewerText.text, { lang: language === "hi" ? "hi" : "en-us" })
      .then(() => { if (waiting && !listening) void start(); })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Could not play audio"));
  }, [interviewerText, muted, player, language, waiting, listening, start]);

  // Stop listening while the interviewer is thinking.
  useEffect(() => { if (!waiting && listening) void stop(); }, [waiting, listening, stop]);

  return (
    <div role="group" className="grid gap-2 rounded-lg border bg-muted/30 p-3" aria-label="Voice controls">
      <div className="flex flex-wrap items-center gap-2">
        {listening ? (
          <Button size="sm" variant="outline" onClick={() => void stop()}><MicOff data-icon="inline-start" /> Pause listening</Button>
        ) : (
          <Button size="sm" onClick={() => void start()} disabled={!waiting || voice.state === "loading"}>
            {voice.state === "loading" ? <Loader2 className="animate-spin" data-icon="inline-start" /> : <Mic data-icon="inline-start" />}
            Start speaking
          </Button>
        )}
        <Button size="sm" variant="ghost" disabled={!interviewerText || speaking}
          onClick={() => interviewerText && void player.speak(interviewerText.text, { lang: language === "hi" ? "hi" : "en-us" })}>
          <Repeat2 data-icon="inline-start" /> Repeat question
        </Button>
        <Button size="sm" variant="ghost" aria-pressed={muted}
          onClick={() => { setMuted(!muted); player.stop(); }}>
          {muted ? <VolumeX data-icon="inline-start" /> : <Volume2 data-icon="inline-start" />}
          {muted ? "Interviewer muted" : "Mute interviewer"}
        </Button>
        <span className="flex-1" />
        <Badge variant={voice.state === "hearing" ? "default" : "outline"} aria-live="polite">
          {speaking ? "Interviewer speaking…" : STATE_LABEL[voice.state]}
        </Badge>
      </div>
      {(voice.error || error) && (
        <Alert variant="destructive"><AlertDescription>{voice.error ?? error}</AlertDescription></Alert>
      )}
      <p className="text-xs text-muted-foreground">
        Speak naturally; a pause of about 1.5 s ends a phrase. Your words appear in the answer box
        to review before sending. Talking over the interviewer stops the audio.
      </p>
    </div>
  );
}
