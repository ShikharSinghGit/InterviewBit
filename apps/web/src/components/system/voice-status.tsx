"use client";

import { AudioLines, CheckCircle2, CircleAlert } from "lucide-react";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useVoiceStatus } from "@/lib/voice/api";

export function VoiceStatusCard() {
  const status = useVoiceStatus();
  const s = status.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><AudioLines className="size-4" aria-hidden /> Voice engine</CardTitle>
        <CardDescription>Speech runs locally on this server. Audio is not stored unless you turn on recording for an interview.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {status.isPending ? <Skeleton className="h-12" /> : s && (
          <>
            {[["Speech-to-text", s.stt_provider, s.stt_model, s.stt_ready, s.stt_detail],
              ["Text-to-speech", s.tts_provider, s.tts_model, s.tts_ready, s.tts_detail]].map(([label, p, m, ok, d]) => (
              <p key={String(label)} className="flex flex-wrap items-center gap-1.5">
                {ok ? <CheckCircle2 className="size-4 text-emerald-600" aria-hidden /> : <CircleAlert className="size-4 text-destructive" aria-hidden />}
                <span className="font-medium">{label}:</span> {String(p)} · <span className="font-mono text-xs">{String(m)}</span>
                <span className="text-muted-foreground">({ok ? "ready" : String(d)})</span>
              </p>
            ))}
            <p className="text-xs text-muted-foreground">{s.voices.length} voices available (including Hindi) · max {s.max_seconds}s per spoken segment.</p>
          </>
        )}
      </CardContent>
    </Card>
  );
}
