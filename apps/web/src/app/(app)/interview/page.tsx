"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CircleHelp, Flag, Loader2, Play, Send, SkipForward, User, UserRound } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { EvaluationCard, scoreTone } from "@/components/practice/evaluation-card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { VoicePanel } from "@/components/interview/voice-panel";
import type { VoiceLanguage } from "@/lib/voice/api";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import type { InterviewSessionT } from "@/lib/api/client";
import { useJob } from "@/lib/api/hooks";
import { practiceKeys, useAttempt, useInterview, useInterviews, useRespond, useStartInterview } from "@/lib/api/practice";
import { cn } from "@/lib/utils";

const TYPES = [
  ["technical", "Technical"], ["coding", "Coding"], ["system_design", "System design"], ["behavioral", "Behavioral"],
] as const;
const selectClass = "h-8 rounded-lg border bg-transparent px-2 text-sm";

function Setup({ onStarted }: { onStarted: (id: string, voiceLanguage: VoiceLanguage | null) => void }) {
  const start = useStartInterview();
  const [type, setType] = useState<(typeof TYPES)[number][0]>("technical");
  const [questions, setQuestions] = useState(4);
  const [followups, setFollowups] = useState(1);
  const [difficulty, setDifficulty] = useState<"easy" | "medium" | "hard">("medium");
  const [voiceMode, setVoiceMode] = useState(false);
  const [language, setLanguage] = useState<VoiceLanguage>("en");
  const [record, setRecord] = useState(false);
  const [consent, setConsent] = useState(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Start a mock interview</CardTitle>
        <CardDescription>
          The AI interviewer asks one question at a time from your kit, probes with follow-ups,
          and adapts difficulty. You get scored feedback at the end.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        <div className="grid gap-3 sm:grid-cols-4">
          <div className="grid gap-1"><Label htmlFor="iv-type">Type</Label>
            <select id="iv-type" className={selectClass} value={type} onChange={(e) => setType(e.target.value as typeof type)}>
              {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select></div>
          <div className="grid gap-1"><Label htmlFor="iv-q">Questions</Label>
            <select id="iv-q" className={selectClass} value={questions} onChange={(e) => setQuestions(Number(e.target.value))}>
              {[2, 3, 4, 5, 6, 8].map((n) => <option key={n} value={n}>{n}</option>)}
            </select></div>
          <div className="grid gap-1"><Label htmlFor="iv-f">Follow-ups per question</Label>
            <select id="iv-f" className={selectClass} value={followups} onChange={(e) => setFollowups(Number(e.target.value))}>
              {[0, 1, 2].map((n) => <option key={n} value={n}>{n}</option>)}
            </select></div>
          <div className="grid gap-1"><Label htmlFor="iv-d">Starting difficulty</Label>
            <select id="iv-d" className={selectClass} value={difficulty} onChange={(e) => setDifficulty(e.target.value as typeof difficulty)}>
              {["easy", "medium", "hard"].map((d) => <option key={d} value={d}>{d}</option>)}
            </select></div>
        </div>
        <fieldset className="grid gap-2 rounded-lg border p-3">
          <legend className="px-1 text-sm font-medium">Voice</legend>
          <label className="flex items-center gap-2 text-sm">
            <Switch checked={voiceMode} onCheckedChange={setVoiceMode} aria-label="Voice interview" />
            Voice interview: the interviewer speaks and you answer out loud
          </label>
          {voiceMode && (
            <div className="grid gap-2 pl-1">
              <label className="flex items-center gap-2 text-sm">Language
                <select aria-label="Voice language" className={selectClass} value={language}
                  onChange={(e) => setLanguage(e.target.value as VoiceLanguage)}>
                  <option value="en">English</option><option value="hi">Hindi</option><option value="auto">Auto-detect</option>
                </select>
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4" checked={record} onChange={(e) => setRecord(e.target.checked)} />
                Save recordings of my spoken answers (off by default)
              </label>
              {record && (
                <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" className="mt-0.5 size-4" checked={consent} aria-label="I consent to recording"
                    onChange={(e) => setConsent(e.target.checked)} />
                  I consent to storing audio recordings of my answers for this interview. They stay
                  private to me and are deleted with the interview or my account.
                </label>
              )}
              <p className="text-xs text-muted-foreground">Without recording, audio is transcribed on this server and discarded immediately.</p>
            </div>
          )}
        </fieldset>
        <div>
          <Button disabled={start.isPending || (voiceMode && record && !consent)} onClick={async () => {
            const s = await start.mutateAsync({ interview_type: type, questions, max_followups: followups, difficulty,
              voice_mode: voiceMode, record_audio: voiceMode && record, recording_consent: voiceMode && record && consent });
            onStarted(s.id, voiceMode ? language : null);
          }}>
            {start.isPending ? <Loader2 className="animate-spin" data-icon="inline-start" /> : <Play data-icon="inline-start" />} Start interview
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function QuestionFeedback({ attemptId }: { attemptId: string }) {
  const attempt = useAttempt(attemptId);
  return attempt.data?.evaluation ? <EvaluationCard evaluation={attempt.data.evaluation} /> : null;
}

function Report({ session }: { session: InterviewSessionT }) {
  const r = session.report as {
    questions?: { index: number; question: string; attempt_id: string; score: number; skipped: boolean }[];
    summary?: string; strengths?: string[]; improvements?: string[]; recommendation?: string;
  };
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div className="grid gap-4">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-end gap-3">
            <CardTitle className={cn("text-4xl tabular-nums", scoreTone(session.overall_score ?? 0))}>
              {Math.round(session.overall_score ?? 0)}<span className="text-base text-muted-foreground">/100</span>
            </CardTitle>
            <Badge variant="outline">AI estimate</Badge>
          </div>
          <CardDescription>{r.summary}</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4 text-sm md:grid-cols-2">
          {!!r.strengths?.length && <div><h3 className="mb-1 font-medium">Strengths</h3><ul className="list-disc pl-5">{r.strengths.map((s) => <li key={s}>{s}</li>)}</ul></div>}
          {!!r.improvements?.length && <div><h3 className="mb-1 font-medium">To improve</h3><ul className="list-disc pl-5">{r.improvements.map((s) => <li key={s}>{s}</li>)}</ul></div>}
          {r.recommendation && <p className="md:col-span-2"><strong>Next:</strong> {r.recommendation}</p>}
        </CardContent>
      </Card>
      <ol className="grid gap-2">
        {(r.questions ?? []).map((q) => (
          <li key={q.attempt_id} className="grid gap-2">
            <button type="button" onClick={() => setOpen(open === q.attempt_id ? null : q.attempt_id)}
              aria-expanded={open === q.attempt_id}
              className="flex items-center gap-3 rounded-lg border p-3 text-left text-sm hover:bg-muted/40">
              <span className={cn("w-12 font-semibold tabular-nums", scoreTone(q.score))}>{Math.round(q.score)}</span>
              <span className="min-w-0 flex-1 truncate">Q{q.index + 1}. {q.question}</span>
              {q.skipped && <Badge variant="outline">skipped</Badge>}
            </button>
            {open === q.attempt_id && <QuestionFeedback attemptId={q.attempt_id} />}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Session({ id, onExit, voiceLanguage }: { id: string; onExit: () => void; voiceLanguage: VoiceLanguage }) {
  const qc = useQueryClient();
  const session = useInterview(id);
  const respond = useRespond(id);
  const [text, setText] = useState("");
  const s = session.data;
  const job = useJob(s?.waiting_for_candidate ? null : s?.job_id ?? null);
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const st = job.data?.status;
    if (st === "succeeded" || st === "failed") {
      void qc.invalidateQueries({ queryKey: practiceKeys.interview(id) });
      void qc.invalidateQueries({ queryKey: practiceKeys.interviews });
    }
  }, [job.data?.status, qc, id]);
  useEffect(() => { bottom.current?.scrollIntoView?.({ block: "end" }); }, [s?.turns?.length]);

  if (!s) return <Card><CardContent><Loader2 className="animate-spin" /></CardContent></Card>;
  const interviewerTurns = (s.turns ?? []).filter((t) => t.role === "interviewer");
  const lastTurn = interviewerTurns.at(-1);
  const lastInterviewer = lastTurn ? { key: `${lastTurn.seq}`, text: lastTurn.content } : null;
  const thinking = (s.status === "starting" || s.status === "active" || s.status === "evaluating") && !s.waiting_for_candidate;

  async function send(action: "answer" | "clarify" | "skip" | "end") {
    if ((action === "answer" || action === "clarify") && !text.trim()) return;
    if (action === "end" && !window.confirm("End the interview now and get feedback?")) return;
    await respond.mutateAsync({ action, text });
    setText("");
  }

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="secondary" className="capitalize">{s.interview_type.replace("_", " ")} interview</Badge>
        <Badge variant="outline">{s.status}</Badge>
        <span className="flex-1" />
        {s.voice_mode && <Badge variant="outline">voice</Badge>}
        <a href={`/api/v1/interviews/${s.id}/transcript.md`} className={buttonVariants({ variant: "ghost", size: "sm" })}>Transcript (.md)</a>
        <Button variant="ghost" size="sm" onClick={onExit}>Back to interviews</Button>
      </div>
      {s.status === "failed" && <Alert variant="destructive"><AlertTitle>The interview stopped</AlertTitle><AlertDescription>{s.error}</AlertDescription></Alert>}
      {s.status === "completed" && (s.clips?.length ?? 0) > 0 && (
        <Card>
          <CardHeader><CardTitle className="text-base">Your recorded answers</CardTitle>
            <CardDescription>Stored because you consented for this interview. Deleted with your account.</CardDescription></CardHeader>
          <CardContent className="grid gap-3">
            {s.clips!.map((c) => (
              <div key={c.id} className="grid gap-1 text-sm">
                <audio controls preload="none" src={`/api/v1/interviews/${s.id}/clips/${c.id}`} className="w-full" />
                <p className="text-xs text-muted-foreground">{c.transcript}</p>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
      {s.status === "completed" ? <Report session={s} /> : (
        <Card>
          <CardContent className="grid gap-4">
            <ol className="grid max-h-[55vh] gap-3 overflow-y-auto" aria-label="Interview transcript" aria-live="polite">
              {(s.turns ?? []).map((t) => {
                const mine = t.role === "candidate";
                return (
                  <li key={t.seq} className={cn("flex gap-2", mine && "flex-row-reverse")}>
                    <span className="mt-1 flex size-7 shrink-0 items-center justify-center rounded-full bg-muted" aria-hidden>
                      {mine ? <User className="size-4" /> : <UserRound className="size-4" />}
                    </span>
                    <div className={cn("max-w-[85%] rounded-xl px-3.5 py-2.5 text-sm whitespace-pre-wrap",
                      mine ? "bg-primary text-primary-foreground" : "border bg-card")}>
                      <span className="sr-only">{mine ? "You" : "Interviewer"}: </span>
                      {t.kind === "followup" && <span className="mb-1 block text-xs text-muted-foreground">Follow-up</span>}
                      {t.content}
                    </div>
                  </li>
                );
              })}
              <div ref={bottom} />
            </ol>
            {thinking ? (
              <div className="grid gap-2" aria-live="polite">
                <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" aria-hidden />
                  {s.status === "evaluating" ? "Scoring your interview…" : job.data?.message ?? "The interviewer is thinking…"}</p>
                <Progress value={job.data?.progress ?? 0} aria-label="Interviewer progress" />
              </div>
            ) : s.waiting_for_candidate && (
              <div className="grid gap-2">
                {s.voice_mode && (
                  <VoicePanel sessionId={s.id} language={voiceLanguage} waiting={s.waiting_for_candidate}
                    interviewerText={lastInterviewer}
                    onTranscript={(t) => setText((prev) => (prev ? `${prev} ${t}` : t))} />
                )}
                <Textarea aria-label="Your answer to the interviewer" rows={5} maxLength={12000} value={text}
                  className={cn(s.interview_type === "coding" && "font-mono text-sm")}
                  placeholder="Answer as you would out loud…" onChange={(e) => setText(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => void send("answer")} disabled={!text.trim() || respond.isPending}><Send data-icon="inline-start" /> Answer</Button>
                  <Button variant="outline" onClick={() => void send("clarify")} disabled={!text.trim() || respond.isPending}><CircleHelp data-icon="inline-start" /> Ask to clarify</Button>
                  <Button variant="ghost" onClick={() => void send("skip")} disabled={respond.isPending}><SkipForward data-icon="inline-start" /> Skip</Button>
                  <span className="flex-1" />
                  <Button variant="ghost" className="text-destructive" onClick={() => void send("end")} disabled={respond.isPending}><Flag data-icon="inline-start" /> End interview</Button>
                </div>
              </div>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function InterviewInner() {
  const interviews = useInterviews();
  const router = useRouter();
  const params = useSearchParams();
  // The open interview lives in the URL so it survives remounts and reloads.
  const active = params.get("session");
  const voiceLanguage = (params.get("lang") as VoiceLanguage | null) ?? "en";
  const setActive = (id: string | null, lang?: VoiceLanguage | null) =>
    router.replace(id ? `/interview?session=${id}${lang ? `&lang=${lang}` : ""}` : "/interview");
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Mock interview</h1>
        <p className="mt-1 text-muted-foreground">A realistic interview with an AI interviewer. Answers aren&apos;t revealed until the end.</p>
      </div>
      {active ? <Session id={active} voiceLanguage={voiceLanguage} onExit={() => setActive(null)} /> : (
        <>
          <Setup onStarted={(id, lang) => setActive(id, lang)} />
          {!!interviews.data?.length && (
            <Card>
              <CardHeader><CardTitle className="text-base">Your interviews</CardTitle></CardHeader>
              <CardContent>
                <ul className="grid gap-1.5">
                  {interviews.data.map((s) => (
                    <li key={s.id}>
                      <button type="button" onClick={() => setActive(s.id)}
                        className="flex w-full items-center gap-3 rounded-lg border p-2.5 text-left text-sm hover:bg-muted/40">
                        <span className={cn("w-10 font-semibold tabular-nums", scoreTone(s.overall_score ?? 0))}>
                          {s.overall_score != null ? Math.round(s.overall_score) : "–"}
                        </span>
                        <span className="flex-1 capitalize">{s.interview_type.replace("_", " ")} · {s.question_budget} questions</span>
                        <Badge variant="outline">{s.status}</Badge>
                        <span className="text-xs text-muted-foreground">{new Date(s.created_at).toLocaleDateString()}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
        </>
      )}
    </div>
  );
}

export default function InterviewPage() {
  return <Suspense><InterviewInner /></Suspense>;
}
