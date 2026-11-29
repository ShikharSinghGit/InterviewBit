"use client";

import { ArrowRight, CalendarClock, CheckCircle2, Circle, Target } from "lucide-react";
import Link from "next/link";

import { AIStatusCard } from "@/components/system/ai-status";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useActiveGoal, useMe, useResumes } from "@/lib/api/hooks";
import { useCurrentKit } from "@/lib/api/kit-hooks";
import { useAttemptHistory } from "@/lib/api/practice";
import { useProgress, useReadinessReports } from "@/lib/api/progress";
import { NextActions, ReadinessCard } from "@/components/progress/widgets";
import { journeySteps } from "@/lib/progress/journey";

export default function DashboardPage() {
  const me = useMe();
  const resumes = useResumes();
  const goal = useActiveGoal();
  const kit = useCurrentKit();
  const attempts = useAttemptHistory(null);
  const progress = useProgress();
  const reports = useReadinessReports();
  const firstName = me.data?.display_name.split(" ")[0];
  const hasAnalysis = (resumes.data ?? []).some((r) => r.latest_analysis_id);
  const steps = journeySteps(hasAnalysis, Boolean(goal.data), kit.data?.status === "active",
    (attempts.data?.length ?? 0) > 0, (reports.data?.length ?? 0) > 0);
  const next = steps.find((s) => !s.done && s.href);

  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          {firstName ? `Welcome, ${firstName}` : "Welcome"}
        </h1>
        <p className="mt-1 text-muted-foreground">Here&apos;s where your preparation stands.</p>
      </div>

      {next && (
        <Card>
          <CardContent className="flex flex-wrap items-center justify-between gap-3 py-1">
            <div>
              <p className="text-sm text-muted-foreground">Next step</p>
              <p className="font-medium">{next.title}</p>
            </div>
            <Link href={next.href!} className={buttonVariants()}>
              Continue <ArrowRight data-icon="inline-end" />
            </Link>
          </CardContent>
        </Card>
      )}

      {progress.data && (
        <div className="grid gap-6 lg:grid-cols-[1fr_1.4fr]">
          <div className="grid content-start gap-3">
            <ReadinessCard d={progress.data} compact />
            <p className="text-sm text-muted-foreground">
              Overall progress {Math.round(progress.data.overall_progress)}% ·{" "}
              {progress.data.questions_attempted}/{progress.data.questions_total} questions attempted ·{" "}
              <Link href="/progress" className="underline underline-offset-4">Full progress</Link>
            </p>
          </div>
          <NextActions d={progress.data} />
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
        <Card>
          <CardHeader>
            <CardTitle>Your preparation journey</CardTitle>
            <CardDescription>Later steps unlock as each milestone is built.</CardDescription>
          </CardHeader>
          <CardContent>
            <ol className="grid gap-4">
              {steps.map((step, i) => (
                <li key={step.title} className="flex gap-3">
                  {step.done ? (
                    <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-emerald-600" aria-label="Done" />
                  ) : (
                    <Circle className="mt-0.5 size-5 shrink-0 text-muted-foreground/50" aria-hidden />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{i + 1}. {step.title}</span>
                      {step.milestone && (
                        <Badge variant="outline" className="text-[10px]">{step.milestone}</Badge>
                      )}
                    </div>
                    <p className="text-sm text-muted-foreground">{step.body}</p>
                  </div>
                </li>
              ))}
            </ol>
          </CardContent>
        </Card>

        <div className="grid gap-6 content-start">
          {goal.data && (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <Target className="size-4" aria-hidden /> Target
                </CardTitle>
              </CardHeader>
              <CardContent className="grid gap-2 text-sm">
                <p className="font-medium">
                  <span className="capitalize">{goal.data.target_level}</span> {goal.data.target_role}
                </p>
                {goal.data.days_until_interview != null ? (
                  <p className="flex items-center gap-1.5 text-muted-foreground">
                    <CalendarClock className="size-4" aria-hidden />
                    {goal.data.days_until_interview} days until your interview
                  </p>
                ) : (
                  <p className="text-muted-foreground">No interview date set.</p>
                )}
              </CardContent>
            </Card>
          )}
          <AIStatusCard showCheck={false} />
        </div>
      </div>
    </div>
  );
}
