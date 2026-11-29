"use client";

import { Download, FileText, Loader2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ActivityBars, LineTrend, SkillBars } from "@/components/progress/charts";
import { NextActions, ReadinessCard, StatusBadge, STATUS_LABEL, TopicList } from "@/components/progress/widgets";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import { useJob } from "@/lib/api/hooks";
import { type ProgressFilters, useCreateReadinessReport, useProgress, useReadinessReports } from "@/lib/api/progress";

function ReadinessReports() {
  const reports = useReadinessReports();
  const create = useCreateReadinessReport();
  const latest = reports.data?.[0];
  const job = useJob(latest?.status === "generating" ? latest.job_id ?? null : null);
  const jobStatus = job.data?.status;
  const { refetch } = reports;
  useEffect(() => {
    if (jobStatus === "succeeded" || jobStatus === "failed") void refetch();
  }, [jobStatus, refetch]);
  const narrative = latest?.narrative as { summary?: string; remaining_gaps?: string[]; plan_until_interview?: string[] } | undefined;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base"><FileText className="size-4" aria-hidden /> Readiness report</CardTitle>
        <CardDescription>The verdict and numbers come from your data; the AI only writes the explanation.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm">
        {latest?.status === "ready" && (
          <div className="grid gap-2">
            <p><Badge>{latest.verdict_text}</Badge> <span className="text-xs text-muted-foreground">{new Date(latest.created_at).toLocaleString()}</span></p>
            {narrative?.summary && <p>{narrative.summary}</p>}
            {!!narrative?.plan_until_interview?.length && (
              <ul className="list-disc pl-5">{narrative.plan_until_interview.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
          </div>
        )}
        {latest?.status === "generating" && <p className="flex items-center gap-2 text-muted-foreground"><Loader2 className="size-4 animate-spin" aria-hidden /> {job.data?.message ?? "Preparing your report…"}</p>}
        {latest?.status === "failed" && <Alert variant="destructive"><AlertDescription>{latest.error}</AlertDescription></Alert>}
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" onClick={() => create.mutate()} disabled={create.isPending || latest?.status === "generating"}>
            {latest ? "Refresh report" : "Generate report"}
          </Button>
          <a href="/api/v1/progress/report.md" className={buttonVariants({ variant: "outline", size: "sm" })}>
            <Download data-icon="inline-start" /> Download (.md)
          </a>
        </div>
      </CardContent>
    </Card>
  );
}

export default function ProgressPage() {
  const [filters, setFilters] = useState<ProgressFilters>({});
  const progress = useProgress(filters);
  const d = progress.data;
  const skillOptions = useMemo(() => d?.skills.map((s) => ({ id: s.skill_id, name: s.name })) ?? [], [d?.skills]);
  const [skillList, setSkillList] = useState<{ id: string; name: string }[]>([]);
  if (!filters.skill_id && skillOptions.length && skillOptions.length !== skillList.length) setSkillList(skillOptions);

  if (progress.isPending) return <Skeleton className="h-96" />;
  if (progress.isError) {
    return (
      <Alert><AlertDescription>{errorMessage(progress.error)}. <Link className="underline" href="/kit">Create your preparation kit</Link> to start tracking progress.</AlertDescription></Alert>
    );
  }
  if (!d) return null;

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Progress</h1>
          <p className="mt-1 text-muted-foreground">Calculated from your saved practice and interview results.</p>
        </div>
      </div>

      <div className="flex flex-wrap items-end gap-3 rounded-lg border p-3" role="group" aria-label="Filters">
        <div className="grid gap-1">
          <Label htmlFor="f-skill">Technology</Label>
          <select id="f-skill" className="h-8 rounded-lg border bg-transparent px-2 text-sm" value={filters.skill_id ?? ""}
            onChange={(e) => setFilters({ ...filters, skill_id: e.target.value || undefined })}>
            <option value="">All technologies</option>
            {skillList.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </div>
        <div className="grid gap-1">
          <Label htmlFor="f-from">From</Label>
          <Input id="f-from" type="date" className="h-8 w-40" value={filters.date_from ?? ""}
            onChange={(e) => setFilters({ ...filters, date_from: e.target.value || undefined })} />
        </div>
        <div className="grid gap-1">
          <Label htmlFor="f-to">To</Label>
          <Input id="f-to" type="date" className="h-8 w-40" value={filters.date_to ?? ""}
            onChange={(e) => setFilters({ ...filters, date_to: e.target.value || undefined })} />
        </div>
        {(filters.skill_id || filters.date_from || filters.date_to) && (
          <Button variant="ghost" size="sm" onClick={() => setFilters({})}>Clear</Button>
        )}
        <p className="ml-auto text-xs text-muted-foreground">Dates filter the trends; statuses use your full history.</p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1.2fr_1fr]">
        <ReadinessCard d={d} />
        <Card>
          <CardHeader>
            <CardDescription>Overall progress (mandatory topics)</CardDescription>
            <CardTitle className="text-5xl tabular-nums">{Math.round(d.overall_progress)}%</CardTitle>
          </CardHeader>
          <CardContent className="grid gap-2 text-sm">
            <p>{d.questions_attempted} of {d.questions_total} questions attempted · {d.evaluations_total} evaluated answers</p>
            {d.days_to_interview != null && <p>{d.days_to_interview} days until your interview ({d.interview_date})</p>}
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(d.status_counts).filter(([, n]) => n > 0).map(([s, n]) => (
                <span key={s} className="flex items-center gap-1 text-xs"><StatusBadge status={s} /> {n}</span>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle className="text-base">Readiness over time</CardTitle><CardDescription>Recomputed week by week from your history.</CardDescription></CardHeader>
          <CardContent><LineTrend points={d.readiness_trend} label="Readiness" countLabel="answers" /></CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle className="text-base">Average answer score</CardTitle><CardDescription>Per day, in the selected range.</CardDescription></CardHeader>
          <CardContent><LineTrend points={d.score_trend} label="Average score" countLabel="answers" /></CardContent>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-[1fr_1.2fr]">
        <Card>
          <CardHeader><CardTitle className="text-base">By technology</CardTitle></CardHeader>
          <CardContent><SkillBars rows={d.skills} /></CardContent>
        </Card>
        <NextActions d={d} />
      </div>

      <div className="grid gap-6 md:grid-cols-3">
        <TopicList title="Strongest topics" rows={d.strong} empty="Practise a few topics to see your strengths." />
        <TopicList title="Weakest topics" rows={d.weak} empty="No weak topics yet." />
        <TopicList title="Revisions due" rows={d.pending_revisions} show="due" empty="Nothing due right now." />
      </div>

      <Card>
        <CardHeader><CardTitle className="text-base">Learning activity</CardTitle><CardDescription>Practice answers and mentor questions per day.</CardDescription></CardHeader>
        <CardContent><ActivityBars points={d.activity} label="Learning activity" /></CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="text-base">All topics</CardTitle></CardHeader>
        <CardContent className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-muted-foreground">
              <tr><th className="py-1.5 pr-3 font-medium">Topic</th><th className="pr-3 font-medium">Status</th>
                <th className="pr-3 font-medium">Mastery</th><th className="pr-3 font-medium">Attempts (practice / mock)</th>
                <th className="font-medium">Next revision</th></tr>
            </thead>
            <tbody>
              {d.topics.map((t) => (
                <tr key={t.topic_id} className="border-t align-top">
                  <td className="py-2 pr-3"><span className="font-medium">{t.title}</span>
                    <span className="block text-xs text-muted-foreground">{t.skill_name}{!t.mandatory && " · optional"}</span>
                    {t.reasons.length > 0 && <span className="block text-xs text-muted-foreground">{t.reasons.join("; ")}</span>}
                  </td>
                  <td className="pr-3"><StatusBadge status={t.status} /></td>
                  <td className="pr-3 tabular-nums">{t.mastery != null ? `${Math.round(t.mastery)}%` : "–"}</td>
                  <td className="pr-3 tabular-nums">{t.practice_attempts} / {t.mock_attempts}</td>
                  <td className="text-xs">{t.revision_due ?? "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-xs text-muted-foreground">
            Statuses: {Object.values(STATUS_LABEL).join(" → ")}. Rules are deterministic (formula v{d.formula_version}).
          </p>
        </CardContent>
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader><CardTitle className="text-base">Mock interview history</CardTitle></CardHeader>
          <CardContent>
            {d.mock_history.length === 0 ? <p className="text-sm text-muted-foreground">No mock interviews yet. <Link className="underline" href="/interview">Start one</Link>.</p> : (
              <ul className="grid gap-1.5 text-sm">
                {d.mock_history.map((m) => (
                  <li key={m.id} className="flex items-center gap-2">
                    <span className="w-10 font-semibold tabular-nums">{m.overall_score != null ? Math.round(m.overall_score) : "–"}</span>
                    <span className="flex-1 capitalize">{m.interview_type.replace("_", " ")}</span>
                    <Badge variant="outline">{m.status}</Badge>
                    <span className="text-xs text-muted-foreground">{new Date(m.created_at).toLocaleDateString()}</span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
        <ReadinessReports />
      </div>
    </div>
  );
}
