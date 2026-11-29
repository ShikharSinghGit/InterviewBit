"use client";

import { Cloud, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import type { AIPreferences } from "@/lib/api/client";
import { useAIHealth } from "@/lib/api/hooks";
import { useAIPreferences, useAIUsage, useSaveAIPreferences } from "@/lib/api/mentor";

export const PURPOSE_LABELS: Record<string, string> = {
  mentor_chat: "AI mentor chat",
  kit_generation: "Preparation kit generation",
  kit_modification: "AI changes to your kit",
  resume_extraction: "Resume analysis",
};

function PreferencesForm({ prefs, cloudAvailable }: { prefs: AIPreferences; cloudAvailable: boolean }) {
  const save = useSaveAIPreferences();
  const [enabled, setEnabled] = useState(prefs.cloud_enabled);
  const [purposes, setPurposes] = useState<string[]>(prefs.cloud_purposes);
  const [prefer, setPrefer] = useState(prefs.prefer_cloud);
  const [consent, setConsent] = useState(prefs.cloud_enabled);

  async function submit() {
    await save.mutateAsync({ cloud_enabled: enabled, cloud_purposes: enabled ? purposes as never : [],
      prefer_cloud: enabled && prefer, consent: enabled && consent });
    toast.success(enabled ? "Cloud AI preferences saved" : "All AI processing is local");
  }

  return (
    <div className="grid gap-4">
      <label className="flex items-center gap-3 text-sm font-medium">
        <Switch checked={enabled} onCheckedChange={setEnabled} aria-label="Allow cloud AI processing" />
        Allow cloud AI for selected features
      </label>
      {enabled && (
        <div className="grid gap-3 rounded-lg border p-3">
          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium">Features that may use the cloud provider</legend>
            {(prefs.eligible_purposes ?? []).map((p) => (
              <label key={p} className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="size-4" checked={purposes.includes(p)}
                  onChange={(e) => setPurposes(e.target.checked ? [...purposes, p] : purposes.filter((x) => x !== p))} />
                {PURPOSE_LABELS[p] ?? p}
              </label>
            ))}
            {(prefs.local_only_purposes ?? []).map((p) => (
              <p key={p} className="flex items-center gap-2 text-sm text-muted-foreground">
                <ShieldCheck className="size-4" aria-hidden /> {PURPOSE_LABELS[p] ?? p}: always local (most sensitive data)
              </p>
            ))}
          </fieldset>
          <label className="flex items-center gap-3 text-sm">
            <Switch checked={prefer} onCheckedChange={setPrefer} aria-label="Prefer cloud" />
            Prefer the cloud provider when allowed (local model becomes the fallback)
          </label>
          <Alert>
            <AlertDescription className="grid gap-1.5">
              <p>Before sending, we remove email addresses, phone numbers, links and your name.
                We <strong>cannot</strong> reliably remove other names (colleagues, employers,
                clients) or other identifying details you type.</p>
              <p>The provider&apos;s own terms apply. Some free tiers use submitted data to improve
                their models. Your data is never used by InterviewReady for training.</p>
            </AlertDescription>
          </Alert>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 size-4" checked={consent} onChange={(e) => setConsent(e.target.checked)}
              aria-label="I consent to cloud processing" />
            I understand and consent to sending the selected features&apos; data (after redaction) to
            the configured cloud AI provider. I can withdraw this at any time.
          </label>
          {!cloudAvailable && (
            <p className="text-xs text-muted-foreground">
              Note: no cloud provider is configured on this server yet, so the local model will keep answering.
            </p>
          )}
        </div>
      )}
      <div>
        <Button onClick={() => void submit()} disabled={save.isPending || (enabled && (!consent || purposes.length === 0))}>
          Save AI preferences
        </Button>
      </div>
    </div>
  );
}

export function AIPrivacyCard() {
  const prefs = useAIPreferences();
  const health = useAIHealth();
  const usage = useAIUsage();
  const cloud = health.data?.providers.find((p) => p.provider === "cloud");

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2"><Cloud className="size-4" aria-hidden /> AI &amp; privacy</CardTitle>
        <CardDescription>
          By default everything runs on the local model and nothing leaves this machine.
          {cloud ? ` Cloud provider: ${cloud.ok ? "configured" : cloud.detail}.` : " No cloud provider is enabled on this server."}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6">
        {prefs.isPending ? <Skeleton className="h-24" /> : prefs.data && (
          <PreferencesForm key={`${prefs.data.cloud_enabled}-${prefs.data.cloud_purposes.join()}`}
            prefs={prefs.data} cloudAvailable={Boolean(cloud?.ok)} />
        )}
        <div className="grid gap-2">
          <h3 className="text-sm font-medium">Where your AI requests went (last {usage.data?.days ?? 30} days)</h3>
          {usage.data?.rows.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted-foreground">
                  <tr><th className="py-1 pr-3 font-medium">Provider</th><th className="pr-3 font-medium">Calls</th>
                    <th className="pr-3 font-medium">Tokens (in/out)</th><th className="font-medium">Est. cost</th></tr>
                </thead>
                <tbody>
                  {usage.data.rows.map((r) => (
                    <tr key={`${r.provider}-${r.model}`} className="border-t">
                      <td className="py-1.5 pr-3">
                        <Badge variant="outline" className="mr-1.5 text-[10px]">{r.locality}</Badge>{r.provider} · {r.model}
                      </td>
                      <td className="pr-3">{r.calls}{r.failures ? ` (${r.failures} failed)` : ""}</td>
                      <td className="pr-3">{r.tokens_in.toLocaleString()} / {r.tokens_out.toLocaleString()}</td>
                      <td>${r.est_cost_usd.toFixed(4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p className="text-sm text-muted-foreground">No AI requests yet.</p>}
        </div>
      </CardContent>
    </Card>
  );
}
