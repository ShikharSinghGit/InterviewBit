"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Loader2, Mic, RotateCcw, SkipForward, Timer } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";

import { EvaluationCard } from "@/components/practice/evaluation-card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { useJob } from "@/lib/api/hooks";
import { useCurrentKit } from "@/lib/api/kit-hooks";
import { useAttempt, useNextQuestion, useSubmitAnswer } from "@/lib/api/practice";
import { formatElapsed } from "@/lib/format";
import { cn } from "@/lib/utils";

function useStopwatch(running: boolean, resetKey: string) {
  const [state, setState] = useState({ key: resetKey, seconds: 0 });
  const seconds = state.key === resetKey ? state.seconds : 0;
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setState((s) => ({ key: resetKey, seconds: (s.key === resetKey ? s.seconds : 0) + 1 })), 1000);
    return () => clearInterval(id);
  }, [running, resetKey]);
  return seconds;
}

function PracticeInner() {
  const qc = useQueryClient();
  const kit = useCurrentKit();
  const params = useSearchParams();
  // Deep link from progress "next steps": /practice?topic=<id>
  const [topicId, setTopicId] = useState<string | null>(() => params.get("topic"));
  const [nonce, setNonce] = useState(0);
  const [exclude, setExclude] = useState<string | undefined>();
  const question = useNextQuestion(topicId, nonce, exclude);
  const submit = useSubmitAnswer();
  const [answer, setAnswer] = useState("");
  const [attemptId, setAttemptId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);
  const attempt = useAttempt(job.data?.status === "succeeded" ? attemptId : null);
  const q = question.data;
  const seconds = useStopwatch(Boolean(q) && !attemptId, `${q?.question_id}-${nonce}`);

  const topics = useMemo(() => (kit.data?.skills ?? []).flatMap((s) =>
    s.topics.map((t) => ({ id: t.id, label: `${s.name} · ${t.title}` }))), [kit.data]);

  function nextQuestion(skipCurrent: boolean) {
    setExclude(skipCurrent ? q?.question_id : undefined);
    setAnswer(""); setAttemptId(null); setJobId(null); setNonce((n) => n + 1);
  }

  function retry() {
    setAnswer(""); setAttemptId(null); setJobId(null);
  }

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!q || !answer.trim()) return;
    const res = await submit.mutateAsync({ question_id: q.question_id, answer, answer_seconds: seconds });
    setAttemptId(res.attempt.id);
    setJobId(res.job_id);
    void qc.invalidateQueries({ queryKey: ["practice", "history"] });
  }

  if (kit.isPending) return <Skeleton className="h-64" />;
  if (!kit.data || !["draft", "active"].includes(kit.data.status)) {
    return (
      <Alert>
        <AlertTitle>Create your preparation kit first</AlertTitle>
        <AlertDescription>Practice questions come from your kit. <Link className="underline" href="/kit">Go to Prep kit</Link></AlertDescription>
      </Alert>
    );
  }

  const evaluating = Boolean(jobId) && job.data?.status !== "succeeded" && job.data?.status !== "failed";
  const isCoding = q?.qtype === "coding";

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Practice</h1>
          <p className="mt-1 text-muted-foreground">One question at a time, with rubric-based feedback.</p>
        </div>
        <Link href="/interview" className={buttonVariants({ variant: "outline" })}><Mic data-icon="inline-start" /> Mock interview</Link>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor="practice-topic">Topic</Label>
        <select id="practice-topic" className="h-8 max-w-md rounded-lg border bg-transparent px-2 text-sm"
          value={topicId ?? ""} onChange={(e) => { setTopicId(e.target.value || null); nextQuestion(false); }}>
          <option value="">Recommended (least practised first)</option>
          {topics.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
        </select>
      </div>

      {question.isPending ? <Skeleton className="h-40" /> : question.isError ? (
        <Alert variant="destructive"><AlertDescription>{errorMessage(question.error)}</AlertDescription></Alert>
      ) : q && (
        <Card>
          <CardHeader>
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge variant="secondary">{q.skill_name}</Badge>
              <span className="text-muted-foreground">{q.topic_title}</span>
              <Badge variant="outline" className="capitalize">{q.qtype.replace("_", " ")}</Badge>
              <Badge variant="outline">{q.difficulty}</Badge>
              {q.attempts > 0 && <span className="text-muted-foreground">practised {q.attempts}×</span>}
            </div>
            <CardTitle className="text-lg leading-snug">{q.prompt}</CardTitle>
            <CardDescription>Answer as you would in an interview. Feedback appears below.</CardDescription>
          </CardHeader>
          <CardContent>
            {!attemptId ? (
              <form className="grid gap-3" onSubmit={(e) => void onSubmit(e)}>
                <Textarea aria-label="Your answer" rows={isCoding ? 12 : 7} value={answer} maxLength={12000}
                  className={cn(isCoding && "font-mono text-sm")}
                  placeholder={isCoding ? "Write your code and explain your approach and complexity…" : "Your answer…"}
                  onChange={(e) => setAnswer(e.target.value)} />
                <div className="flex flex-wrap items-center gap-2">
                  <Button type="submit" disabled={!answer.trim() || submit.isPending}>
                    {submit.isPending && <Loader2 className="animate-spin" data-icon="inline-start" />} Submit answer
                  </Button>
                  <Button type="button" variant="ghost" onClick={() => nextQuestion(true)}><SkipForward data-icon="inline-start" /> Different question</Button>
                  <span className="ml-auto flex items-center gap-1 text-xs text-muted-foreground tabular-nums"><Timer className="size-3.5" aria-hidden /> {formatElapsed(seconds)}</span>
                </div>
              </form>
            ) : (
              <div className="grid gap-2 text-sm">
                <p className="text-muted-foreground">Your answer</p>
                <p className={cn("rounded-lg bg-muted/50 p-3 whitespace-pre-wrap", isCoding && "font-mono text-xs")}>{answer}</p>
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {evaluating && (
        <Card>
          <CardContent className="grid gap-2" aria-live="polite">
            <p className="flex items-center gap-2 text-sm font-medium"><Loader2 className="size-4 animate-spin" aria-hidden /> {job.data?.message ?? "Queued"}</p>
            <Progress value={job.data?.progress ?? 0} aria-label="Evaluation progress" />
            <p className="text-xs text-muted-foreground">Grading with a local model usually takes 10–30 seconds.</p>
          </CardContent>
        </Card>
      )}
      {job.data?.status === "failed" && (
        <Alert variant="destructive"><AlertDescription>{job.data.error}</AlertDescription></Alert>
      )}
      {attempt.data?.evaluation && (
        <>
          <EvaluationCard evaluation={attempt.data.evaluation} />
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={retry}><RotateCcw data-icon="inline-start" /> Try again</Button>
            <Button onClick={() => nextQuestion(true)}><SkipForward data-icon="inline-start" /> Next question</Button>
          </div>
        </>
      )}
    </div>
  );
}

export default function PracticePage() {
  return <Suspense><PracticeInner /></Suspense>;
}
