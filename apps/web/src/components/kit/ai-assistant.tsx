"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CircleMinus, CirclePlus, Loader2, PencilLine, Send, Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import type { Kit, Proposal } from "@/lib/api/client";
import { useJob } from "@/lib/api/hooks";
import { proposalKeys, useCreateProposal, useDecideProposal, useProposals } from "@/lib/api/kit-hooks";
import { cn } from "@/lib/utils";

export const EXAMPLES = [
  "Add AWS to my preparation roadmap",
  "I have only 15 days left. Optimise my roadmap",
  "Increase the priority of System Design",
  "Generate more coding questions for my weakest technology",
];

const KIND_ICON = { add: CirclePlus, remove: CircleMinus, update: PencilLine } as const;

export function impactLabels(impact: Proposal["changes"][number]["impact"]): string[] {
  const out: string[] = [];
  if (impact.topics_added) out.push(`+${impact.topics_added} topics`);
  if (impact.questions_added) out.push(`+${impact.questions_added} questions`);
  if (impact.topics_removed) out.push(`−${impact.topics_removed} topics`);
  if (impact.questions_removed) out.push(`−${impact.questions_removed} questions`);
  return out;
}

function Thinking({ proposal }: { proposal: Proposal }) {
  const qc = useQueryClient();
  const job = useJob(proposal.job_id ?? null);
  const status = job.data?.status;
  useEffect(() => {
    if (status === "succeeded" || status === "failed") {
      void qc.invalidateQueries({ queryKey: proposalKeys.list(proposal.kit_id) });
    }
  }, [status, qc, proposal.kit_id]);
  return (
    <div className="grid gap-2" aria-live="polite">
      <p className="flex items-center gap-2 text-sm font-medium">
        <Loader2 className="size-4 animate-spin" aria-hidden /> Working on: &ldquo;{proposal.request}&rdquo;
      </p>
      <Progress value={job.data?.progress ?? 0} aria-label="Proposal progress" />
      <p className="text-xs text-muted-foreground">{job.data?.message ?? "Queued"} · usually under a minute or two</p>
    </div>
  );
}

export function ProposalReview({ proposal, kit }: { proposal: Proposal; kit: Kit }) {
  const decide = useDecideProposal(kit.id);
  const [selected, setSelected] = useState<Set<number>>(() => new Set(proposal.changes.map((c) => c.index)));
  const toggle = (i: number) => setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(i)) next.delete(i); else next.add(i);
    return next;
  });

  async function apply() {
    const result = await decide.mutateAsync({ id: proposal.id, approve: true, indexes: [...selected].sort() });
    toast.success(`Applied ${result.proposal.applied_indexes.length} change(s) as version ${result.proposal.applied_version}`);
  }

  return (
    <div className="grid gap-3">
      <div>
        <p className="text-sm font-medium">{proposal.understanding ?? proposal.request}</p>
        {proposal.message && <p className="text-sm text-muted-foreground">{proposal.message}</p>}
      </div>
      {proposal.is_stale && (
        <Alert variant="destructive">
          <AlertTitle>This proposal is out of date</AlertTitle>
          <AlertDescription>Your kit changed after it was made. Ask again for an up-to-date proposal.</AlertDescription>
        </Alert>
      )}
      <fieldset className="grid gap-2" disabled={proposal.is_stale || decide.isPending}>
        <legend className="sr-only">Proposed changes</legend>
        {proposal.changes.map((c) => {
          const Icon = KIND_ICON[c.kind as keyof typeof KIND_ICON] ?? PencilLine;
          const checked = selected.has(c.index);
          return (
            <label key={c.index} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3 text-sm",
              checked ? "border-primary/50 bg-muted/40" : "opacity-70")}>
              <input type="checkbox" className="mt-1 size-4 accent-current" checked={checked}
                onChange={() => toggle(c.index)} aria-label={c.title} />
              <div className="min-w-0 flex-1">
                <p className="flex items-center gap-1.5 font-medium">
                  <Icon className={cn("size-4 shrink-0", c.kind === "remove" ? "text-destructive" : "text-muted-foreground")} aria-hidden />
                  {c.title}
                </p>
                <p className="text-muted-foreground">{c.reason}</p>
                {c.details.length > 0 && (
                  <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                    {c.details.slice(0, 8).map((d, i) => <li key={i}>{d}</li>)}
                    {c.details.length > 8 && <li>…and {c.details.length - 8} more</li>}
                  </ul>
                )}
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {impactLabels(c.impact).map((l) => <Badge key={l} variant="outline" className="text-[10px]">{l}</Badge>)}
                </div>
              </div>
            </label>
          );
        })}
      </fieldset>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void apply()} disabled={proposal.is_stale || decide.isPending || selected.size === 0}>
          {decide.isPending ? <Loader2 className="animate-spin" data-icon="inline-start" /> : <Sparkles data-icon="inline-start" />}
          Apply {selected.size} selected change{selected.size === 1 ? "" : "s"}
        </Button>
        <Button variant="ghost" disabled={decide.isPending}
          onClick={() => decide.mutate({ id: proposal.id, approve: false })}>
          <X data-icon="inline-start" /> Reject
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        Applying creates a new kit version (you can restore the previous one from History).
      </p>
    </div>
  );
}

/** Conversational kit modification: the AI proposes, you approve. */
export function AiAssistant({ kit }: { kit: Kit }) {
  const proposals = useProposals(kit.id);
  const create = useCreateProposal(kit.id);
  const [request, setRequest] = useState("");
  const latest = proposals.data?.[0];
  const busy = latest?.status === "generating" || create.isPending;

  async function submit(text: string) {
    if (text.trim().length < 3) return;
    await create.mutateAsync({ mode: "request", request: text.trim() });
    setRequest("");
  }

  return (
    <Card id="ai-assistant">
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><Sparkles className="size-4" aria-hidden /> Ask AI to change your kit</CardTitle>
        <CardDescription>
          Describe what you want. The AI proposes specific changes; nothing changes until you
          approve them.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {latest?.status === "generating" && <Thinking proposal={latest} />}
        {latest?.status === "ready" && <ProposalReview key={latest.id} proposal={latest} kit={kit} />}
        {latest && (latest.status === "no_changes" || latest.status === "failed") && (
          <Alert variant={latest.status === "failed" ? "destructive" : "default"}>
            <AlertTitle>{latest.status === "failed" ? "The AI couldn't complete that request" : "No changes proposed"}</AlertTitle>
            <AlertDescription>{latest.error ?? latest.message ?? "Try rephrasing your request."}</AlertDescription>
          </Alert>
        )}
        {latest?.status !== "ready" && (
          <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); void submit(request); }}>
            <Textarea aria-label="What should change?" rows={2} maxLength={1000} value={request}
              placeholder="e.g. I have only 15 days left. Optimise my roadmap." disabled={busy}
              onChange={(e) => setRequest(e.target.value)} />
            <div className="flex flex-wrap items-center gap-1.5">
              {EXAMPLES.map((ex) => (
                <button key={ex} type="button" disabled={busy} onClick={() => setRequest(ex)}
                  className="rounded-full border px-2.5 py-1 text-xs text-muted-foreground hover:bg-muted disabled:opacity-50">
                  {ex}
                </button>
              ))}
              <span className="flex-1" />
              <Button type="submit" disabled={busy || request.trim().length < 3}>
                <Send data-icon="inline-start" /> Ask AI
              </Button>
            </div>
          </form>
        )}
        {(proposals.data?.length ?? 0) > 1 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">Earlier requests</summary>
            <ul className="mt-2 grid gap-1">
              {proposals.data!.slice(1, 8).map((p) => (
                <li key={p.id} className="flex items-center gap-2">
                  <Badge variant="outline" className="text-[10px]">{p.status.replace("_", " ")}</Badge>
                  <span className="truncate">{p.request}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </CardContent>
    </Card>
  );
}
