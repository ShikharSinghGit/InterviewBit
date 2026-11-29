"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ImageIcon, Loader2, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { useJob } from "@/lib/api/hooks";
import {
  imageUrl, useDeleteIllustration, useRequestIllustration, useTopicIllustrations, useVisualsStatus,
  visualsKeys,
} from "@/lib/api/visuals";

/**
 * Optional decorative illustration for a topic (local ComfyUI + SDXL). Renders nothing unless
 * the server has image generation enabled. Diagrams come from the mentor as Mermaid instead.
 */
export function TopicIllustration({ topicId }: { topicId: string }) {
  const status = useVisualsStatus();
  const enabled = Boolean(status.data?.enabled);
  const images = useTopicIllustrations(topicId, enabled);
  const request = useRequestIllustration(topicId);
  const remove = useDeleteIllustration(topicId);
  const [jobId, setJobId] = useState<string | null>(null);
  const job = useJob(jobId);
  const qc = useQueryClient();
  const jobStatus = job.data?.status;

  useEffect(() => {
    if (jobStatus === "succeeded" || jobStatus === "failed") {
      void qc.invalidateQueries({ queryKey: visualsKeys.topic(topicId) });
    }
  }, [jobStatus, qc, topicId]);

  if (!enabled) return null;
  const running = Boolean(jobId) && jobStatus !== "succeeded" && jobStatus !== "failed";

  return (
    <div className="grid gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" disabled={running || request.isPending || !status.data?.ready}
          title={status.data?.ready ? undefined : status.data?.detail}
          onClick={() => request.mutate(undefined, { onSuccess: (j) => setJobId(j.id) })}>
          {running ? <Loader2 data-icon="inline-start" className="animate-spin" /> : <ImageIcon data-icon="inline-start" />}
          {running ? (job.data?.message ?? "Queued") : "Generate illustration"}
        </Button>
        {jobStatus === "failed" && <span className="text-xs text-destructive">{job.data?.error}</span>}
        {!status.data?.ready && <span className="text-xs text-muted-foreground">{status.data?.detail}</span>}
      </div>
      {images.data && images.data.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {images.data.map((img) => (
            <li key={img.id} className="group relative">
              {/* eslint-disable-next-line @next/next/no-img-element -- private, auth-cookie image */}
              <img src={imageUrl(img.id)} alt="AI-generated illustration for this topic"
                width={img.width} height={img.height} className="h-28 w-auto rounded-md border" />
              <Button size="icon-xs" variant="secondary" aria-label="Delete illustration"
                className="absolute top-1 right-1 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                onClick={() => remove.mutate(img.id)}>
                <Trash2 />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
