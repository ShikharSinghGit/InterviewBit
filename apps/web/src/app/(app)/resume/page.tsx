"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Download, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { AnalysisView } from "@/components/resume/analysis-view";
import { GoalForm } from "@/components/resume/goal-form";
import { UploadCard } from "@/components/resume/upload-card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage, type Resume } from "@/lib/api/client";
import {
  queryKeys,
  useActiveGoal,
  useAnalysis,
  useDeleteResume,
  useJob,
  useReanalyze,
  useResumes,
} from "@/lib/api/hooks";

function AnalysisProgress({ resume }: { resume: Resume }) {
  const qc = useQueryClient();
  const job = useJob(resume.latest_job_id ?? null);
  const status = job.data?.status;

  useEffect(() => {
    if (status === "succeeded" || status === "failed") {
      void qc.invalidateQueries({ queryKey: queryKeys.resumes });
    }
  }, [status, qc]);

  return (
    <Card>
      <CardContent className="grid gap-3 py-2" aria-live="polite">
        <div className="flex items-center gap-2 font-medium">
          <Loader2 className="size-4 animate-spin" aria-hidden />
          Analysing {resume.original_filename}
        </div>
        <Progress value={job.data?.progress ?? 0} aria-label="Analysis progress" />
        <p className="text-sm text-muted-foreground">
          {job.data?.message ?? "Queued"}. This takes 1–3 minutes on a local model; you can leave
          this page and come back.
        </p>
        {status === "queued" && (
          <p className="text-xs text-muted-foreground">
            Waiting for the background worker (<code>uv run python -m app.worker</code>).
          </p>
        )}
      </CardContent>
    </Card>
  );
}

export default function ResumePage() {
  const resumes = useResumes();
  const goal = useActiveGoal();
  const reanalyze = useReanalyze();
  const remove = useDeleteResume();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);

  const list = resumes.data ?? [];
  const current = list.find((r) => r.id === selectedId) ?? list[0];
  const analysis = useAnalysis(current?.latest_analysis_id ? current.id : null,
    current?.status !== "processing");

  async function onDelete(resume: Resume) {
    if (!window.confirm(`Delete "${resume.original_filename}" and its analysis? This cannot be undone.`)) return;
    try {
      await remove.mutateAsync(resume.id);
      setSelectedId(null);
      toast.success("Resume deleted");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function onReanalyze(resume: Resume) {
    try {
      await reanalyze.mutateAsync(resume.id);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  if (resumes.isPending) return <Skeleton className="h-64 w-full" />;
  if (resumes.isError) {
    return <Alert variant="destructive"><AlertDescription>{errorMessage(resumes.error)}</AlertDescription></Alert>;
  }

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Resume analysis</h1>
          <p className="mt-1 text-muted-foreground">
            What your resume shows, what it only claims, and what to prepare.
          </p>
        </div>
        {current && !replacing && (
          <Button variant="outline" onClick={() => setReplacing(true)}>Upload another version</Button>
        )}
      </div>

      {(!current || replacing) && (
        <UploadCard onUploaded={(id) => { setSelectedId(id); setReplacing(false); }} />
      )}

      {current && (
        <>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            {list.length > 1 ? (
              <select aria-label="Choose resume" value={current.id}
                onChange={(e) => setSelectedId(e.target.value)}
                className="h-8 max-w-xs rounded-lg border bg-transparent px-2.5">
                {list.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.original_filename} ({new Date(r.created_at).toLocaleDateString()})
                  </option>
                ))}
              </select>
            ) : (
              <span className="font-medium">{current.original_filename}</span>
            )}
            <Badge variant={current.status === "failed" ? "destructive" : "outline"}>{current.status}</Badge>
            <span className="flex-1" />
            <a href={`/api/v1/resumes/${current.id}/file`}
              className={buttonVariants({ variant: "ghost", size: "sm" })}>
              <Download data-icon="inline-start" /> Original
            </a>
            <Button variant="ghost" size="sm" onClick={() => void onReanalyze(current)}
              disabled={current.status === "processing" || reanalyze.isPending}>
              <RefreshCw data-icon="inline-start" /> Re-analyse
            </Button>
            <Button variant="ghost" size="sm" onClick={() => void onDelete(current)}
              disabled={remove.isPending} className="text-destructive">
              <Trash2 data-icon="inline-start" /> Delete
            </Button>
          </div>

          {current.status === "processing" && <AnalysisProgress resume={current} />}

          {current.status === "failed" && (
            <Alert variant="destructive">
              <AlertTitle>We couldn&apos;t analyse this resume</AlertTitle>
              <AlertDescription>{current.error ?? "Unknown error"}</AlertDescription>
            </Alert>
          )}

          {current.status !== "processing" && analysis.data && (
            <div className="grid gap-6 xl:grid-cols-[1fr_380px] xl:items-start">
              <AnalysisView analysis={analysis.data} />
              <div className="xl:sticky xl:top-20">
                {/* Keyed by analysis, NOT goal id: each save creates a new goal version, and a
                    changing key would remount the form mid-questionnaire. */}
                {goal.isSuccess && (
                  <GoalForm key={analysis.data.id} goal={goal.data} analysis={analysis.data} />
                )}
              </div>
            </div>
          )}
          {current.status !== "processing" && current.latest_analysis_id && analysis.isPending && (
            <Skeleton className="h-64 w-full" />
          )}
        </>
      )}
    </div>
  );
}
