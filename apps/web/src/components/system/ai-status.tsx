"use client";

import { CheckCircle2, CircleAlert, Cpu, Loader2, Play } from "lucide-react";
import { useState } from "react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import { useAIHealth, useJob, useStartAICheck } from "@/lib/api/hooks";

/** Shows which local models are configured/installed and runs an end-to-end AI check
 *  (API → job queue → worker → Ollama → schema-validated JSON). */
export function AIStatusCard({ showCheck = true }: { showCheck?: boolean }) {
  const health = useAIHealth();
  const start = useStartAICheck();
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);

  const installed = new Set(health.data?.providers.flatMap((p) => p.models ?? []) ?? []);
  const checkModel = health.data?.purposes.find((p) => p.purpose === "system_check")?.chain[0];
  const checkModelName = checkModel?.split("/").slice(1).join("/");
  const modelMissing = Boolean(checkModelName && health.data && !installed.has(checkModelName));

  async function runCheck() {
    const created = await start.mutateAsync();
    setJobId(created.id);
  }

  const result = job.data?.result as
    | { output: { greeting: string; interview_tip: string; topic: string }; model: string;
        latency_ms: number; tokens_per_second: number | null; repaired: boolean }
    | null
    | undefined;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Cpu className="size-4" aria-hidden /> AI engine
        </CardTitle>
        <CardDescription>Local models via Ollama. Nothing leaves this machine.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {health.isPending ? (
          <Skeleton className="h-16 w-full" />
        ) : health.isError ? (
          <Alert variant="destructive">
            <AlertDescription>{errorMessage(health.error)}</AlertDescription>
          </Alert>
        ) : (
          <div className="grid gap-3">
            {health.data.providers.map((p) => (
              <div key={p.provider} className="flex flex-wrap items-center gap-2 text-sm">
                {p.ok ? <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
                  : <CircleAlert className="size-4 text-destructive" aria-hidden />}
                <span className="font-medium capitalize">{p.provider}</span>
                <span className="text-muted-foreground">
                  {p.ok ? `${p.models?.length ?? 0} model(s) installed` : p.detail}
                </span>
              </div>
            ))}
            <div className="flex flex-wrap gap-1.5">
              {health.data.purposes.map((p) => (
                <Badge key={p.purpose} variant="outline" className="font-mono text-[11px]">
                  {p.purpose} → {p.chain.join(" › ")}
                </Badge>
              ))}
            </div>
            {modelMissing && (
              <Alert>
                <AlertTitle>Model not installed</AlertTitle>
                <AlertDescription>
                  Run <code className="font-mono">ollama pull {checkModelName}</code> or set{" "}
                  <code className="font-mono">LLM_MODEL</code> in your <code>.env</code>.
                </AlertDescription>
              </Alert>
            )}
          </div>
        )}

        {showCheck && (
          <div className="grid gap-3 border-t pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm text-muted-foreground">
                Run a full round trip through the job queue and the model.
              </p>
              <Button onClick={runCheck} variant="outline"
                disabled={start.isPending || job.data?.status === "running" || job.data?.status === "queued"}>
                {start.isPending ? <Loader2 className="animate-spin" data-icon="inline-start" />
                  : <Play data-icon="inline-start" />}
                Run AI check
              </Button>
            </div>
            {start.error && (
              <Alert variant="destructive"><AlertDescription>{errorMessage(start.error)}</AlertDescription></Alert>
            )}
            {job.data && (
              <div className="grid gap-2" aria-live="polite">
                <div className="flex items-center justify-between text-sm">
                  <span>{job.data.message}</span>
                  <Badge variant={job.data.status === "failed" ? "destructive"
                    : job.data.status === "succeeded" ? "default" : "secondary"}>
                    {job.data.status}
                  </Badge>
                </div>
                <Progress value={job.data.progress} aria-label="AI check progress" />
                {job.data.status === "queued" && (
                  <p className="text-xs text-muted-foreground">
                    Waiting for the worker. Is <code>uv run python -m app.worker</code> running?
                  </p>
                )}
                {job.data.error && <p className="text-sm text-destructive">{job.data.error}</p>}
                {result && (
                  <div className="rounded-lg border bg-muted/40 p-3 text-sm">
                    <p>{result.output.greeting}</p>
                    <p className="mt-1.5"><span className="font-medium">Tip ({result.output.topic}):</span>{" "}
                      {result.output.interview_tip}</p>
                    <p className="mt-2 font-mono text-xs text-muted-foreground">
                      {result.model} · {(result.latency_ms / 1000).toFixed(1)}s
                      {result.tokens_per_second ? ` · ${result.tokens_per_second} tok/s` : ""}
                      {result.repaired ? " · repaired" : ""}
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
