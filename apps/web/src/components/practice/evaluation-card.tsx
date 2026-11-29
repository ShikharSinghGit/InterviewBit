"use client";

import { AlertTriangle, CheckCircle2, CircleHelp, Lightbulb } from "lucide-react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Markdown } from "@/components/mentor/markdown";
import type { EvaluationT } from "@/lib/api/client";
import { cn } from "@/lib/utils";

export function scoreTone(score: number) {
  return score >= 75 ? "text-emerald-600" : score >= 50 ? "text-amber-600" : "text-destructive";
}

export function EvaluationCard({ evaluation }: { evaluation: EvaluationT }) {
  const e = evaluation;
  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-end gap-3">
          <CardTitle className={cn("text-4xl tabular-nums", scoreTone(e.score))}>
            {Math.round(e.score)}<span className="text-base text-muted-foreground">/100</span>
          </CardTitle>
          <Badge variant="outline">{e.source === "auto" ? "No answer given" : "AI estimate"}</Badge>
          <Badge variant="secondary" className="capitalize">{e.rubric_key.replace("_", " ")} rubric {e.rubric_version}</Badge>
        </div>
        <CardDescription>
          Scored per criterion (0–4) by {e.model ?? "the system"}; the total is calculated from the
          rubric weights. AI scores are estimates, not a guarantee of interview results.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-5">
        {e.flags.includes("instruction_like_text") && (
          <Alert>
            <AlertTriangle aria-hidden />
            <AlertDescription>Your answer contained text that looks like instructions to the AI. It was treated as part of your answer.</AlertDescription>
          </Alert>
        )}
        <ul className="grid gap-3" aria-label="Score by criterion">
          {e.criteria.map((c) => (
            <li key={c.key} className="grid gap-1">
              <div className="flex items-center justify-between gap-2 text-sm">
                <span className="font-medium">{c.label} <span className="text-xs font-normal text-muted-foreground">({c.weight}%)</span></span>
                <span className="tabular-nums" aria-label={`${c.score} out of 4`}>{c.score}/4</span>
              </div>
              <div className="h-1.5 rounded-full bg-muted" aria-hidden>
                <div className={cn("h-1.5 rounded-full", c.score >= 3 ? "bg-emerald-500" : c.score === 2 ? "bg-amber-500" : "bg-destructive")}
                  style={{ width: `${(c.score / 4) * 100}%` }} />
              </div>
              <p className="text-xs text-muted-foreground">{c.justification}</p>
            </li>
          ))}
        </ul>
        <div className="grid gap-4 md:grid-cols-2">
          {e.strengths.length > 0 && (
            <div>
              <h3 className="mb-1.5 flex items-center gap-1.5 text-sm font-medium"><CheckCircle2 className="size-4 text-emerald-600" aria-hidden /> What went well</h3>
              <ul className="list-disc pl-5 text-sm">{e.strengths.map((s) => <li key={s}>{s}</li>)}</ul>
            </div>
          )}
          {e.missing_concepts.length > 0 && (
            <div>
              <h3 className="mb-1.5 flex items-center gap-1.5 text-sm font-medium"><CircleHelp className="size-4 text-amber-600" aria-hidden /> Missing or incorrect</h3>
              <ul className="list-disc pl-5 text-sm">{e.missing_concepts.map((s) => <li key={s}>{s}</li>)}</ul>
            </div>
          )}
        </div>
        {e.next_step && (
          <p className="flex gap-2 rounded-lg bg-muted/50 p-3 text-sm">
            <Lightbulb className="mt-0.5 size-4 shrink-0" aria-hidden /> <span><strong>Next:</strong> {e.next_step}</span>
          </p>
        )}
        {e.improved_answer && (
          <details className="rounded-lg border p-3">
            <summary className="cursor-pointer text-sm font-medium">See an improved answer</summary>
            <div className="mt-2"><Markdown>{e.improved_answer}</Markdown></div>
          </details>
        )}
      </CardContent>
    </Card>
  );
}
