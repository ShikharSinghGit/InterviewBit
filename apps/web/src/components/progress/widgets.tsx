"use client";

import { AlertTriangle, ArrowRight, CheckCircle2, Circle, CircleDot, Clock, Mic, RefreshCw, Sparkles } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type { ProgressDashboard, TopicProgressRow } from "@/lib/api/client";

export const STATUS_LABEL: Record<string, string> = {
  not_started: "Not started", in_progress: "In progress", practiced: "Practiced",
  assessed: "Assessed", needs_revision: "Needs revision", completed: "Completed",
};
const STATUS_ICON = {
  not_started: Circle, in_progress: CircleDot, practiced: CircleDot, assessed: CheckCircle2,
  needs_revision: AlertTriangle, completed: CheckCircle2,
} as const;

/** Status always carries icon + text (never colour alone). */
export function StatusBadge({ status }: { status: string }) {
  const Icon = STATUS_ICON[status as keyof typeof STATUS_ICON] ?? Circle;
  return (
    <Badge variant={status === "needs_revision" ? "destructive" : status === "completed" ? "default" : "outline"}
      className="gap-1 whitespace-nowrap">
      <Icon className="size-3" aria-hidden />{STATUS_LABEL[status] ?? status}
    </Badge>
  );
}

export function ReadinessCard({ d, compact = false }: { d: ProgressDashboard; compact?: boolean }) {
  const r = d.readiness;
  const pct = (x: number) => `${Math.round(x * 100)}%`;
  return (
    <Card>
      <CardHeader>
        <CardDescription>Interview readiness (estimate)</CardDescription>
        <div className="flex flex-wrap items-end gap-2">
          <CardTitle className="text-5xl tabular-nums">{Math.round(r.score)}</CardTitle>
          <span className="pb-1 text-sm text-muted-foreground">/100 · ±{Math.round(r.band)} · {r.confidence} confidence</span>
        </div>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {!compact && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
            <div><dt className="text-xs text-muted-foreground">Mastery (35%)</dt><dd className="tabular-nums">{pct(r.mastery)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Coverage (25%)</dt><dd className="tabular-nums">{pct(r.coverage)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Mock interviews (30%)</dt><dd className="tabular-nums">{pct(r.mock)}</dd></div>
            <div><dt className="text-xs text-muted-foreground">Revision debt (−10%)</dt><dd className="tabular-nums">{pct(r.debt)}</dd></div>
          </dl>
        )}
        <p className="text-xs text-muted-foreground">
          Calculated from {r.evaluations} evaluated answers (formula v{r.formula_version}).
          AI-assisted estimate; it doesn&apos;t predict interview outcomes.
        </p>
      </CardContent>
    </Card>
  );
}

const ACTION_ICON = { revise: RefreshCw, review_changed: AlertTriangle, practise_weak: CircleDot,
  start: Circle, mock: Mic, focus: Clock } as const;

export function NextActions({ d }: { d: ProgressDashboard }) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">Recommended next steps</CardTitle></CardHeader>
      <CardContent>
        {d.next_actions.length === 0 ? (
          <p className="text-sm text-muted-foreground">You&apos;re on track. Keep practising regularly.</p>
        ) : (
          <ol className="grid gap-2">
            {d.next_actions.map((a, i) => {
              const Icon = ACTION_ICON[a.kind as keyof typeof ACTION_ICON] ?? Sparkles;
              const href = a.kind === "mock" ? "/interview" : a.topic_id ? `/practice?topic=${a.topic_id}` : "/practice";
              return (
                <li key={`${a.kind}-${a.topic_id ?? i}`}>
                  <Link href={href} className="flex items-start gap-2.5 rounded-lg p-2 text-sm hover:bg-muted/50">
                    <Icon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 flex-1"><span className="font-medium">{a.title}</span>
                      <span className="block text-muted-foreground">{a.detail}</span></span>
                    <ArrowRight className="mt-0.5 size-4 text-muted-foreground" aria-hidden />
                  </Link>
                </li>
              );
            })}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

export function TopicList({ title, rows, empty, show = "mastery" }: {
  title: string; rows: TopicProgressRow[]; empty: string; show?: "mastery" | "due";
}) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-base">{title}</CardTitle></CardHeader>
      <CardContent>
        {rows.length === 0 ? <p className="text-sm text-muted-foreground">{empty}</p> : (
          <ul className="grid gap-2 text-sm">
            {rows.map((t) => (
              <li key={t.topic_id} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate">{t.title} <span className="text-muted-foreground">· {t.skill_name}</span></span>
                <span className="text-xs tabular-nums text-muted-foreground">
                  {show === "due" ? (t.revision_overdue ? `overdue since ${t.revision_due}` : `due ${t.revision_due}`)
                    : t.mastery != null ? `${Math.round(t.mastery)}%` : "–"}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
