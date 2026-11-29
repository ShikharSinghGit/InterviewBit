"use client";

import { CheckCircle2, CircleAlert, CircleOff, ImageIcon } from "lucide-react";

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useVisualsStatus } from "@/lib/api/visuals";

export function VisualsStatusCard() {
  const status = useVisualsStatus();
  const s = status.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><ImageIcon className="size-4" aria-hidden /> Images &amp; diagrams</CardTitle>
        <CardDescription>
          The mentor draws technical diagrams (Mermaid) and can read images you attach, using a
          local vision model. Images are never sent to a cloud provider.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-2 text-sm">
        {status.isPending ? <Skeleton className="h-6" /> : s && (
          <p className="flex flex-wrap items-center gap-1.5">
            {!s.enabled ? <CircleOff className="size-4 text-muted-foreground" aria-hidden />
              : s.ready ? <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
                : <CircleAlert className="size-4 text-destructive" aria-hidden />}
            <span className="font-medium">Illustration generator:</span>
            {s.enabled ? <>{s.provider} · <span className="font-mono text-xs">{s.model}</span></> : "off"}
            <span className="text-muted-foreground">({s.enabled && s.ready ? "ready" : s.detail})</span>
          </p>
        )}
      </CardContent>
    </Card>
  );
}
