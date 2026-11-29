"use client";

import { AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useAdminOverview, useAdminProviders } from "@/lib/api/admin";

const n = new Intl.NumberFormat();
const usd = (v: string | number) => `$${Number(v).toFixed(4)}`;
const ms = (v: number | null | undefined) =>
  v == null ? "–" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${v} ms`;
const th = "py-1.5 pr-3 text-left font-normal text-muted-foreground";
const td = "py-1.5 pr-3 tabular-nums";

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold tabular-nums">{typeof value === "number" ? n.format(value) : value}</p>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function AdminOverviewPanel() {
  const [days, setDays] = useState(7);
  const ov = useAdminOverview(days);
  const providers = useAdminProviders();
  const d = ov.data;

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <label htmlFor="admin-days" className="text-muted-foreground">Period</label>
        <select id="admin-days" className="h-8 rounded-lg border bg-transparent px-2" value={days}
          onChange={(e) => setDays(Number(e.target.value))}>
          {[1, 7, 30, 90].map((v) => <option key={v} value={v}>{v === 1 ? "Last 24 hours" : `Last ${v} days`}</option>)}
        </select>
        <span className="text-xs text-muted-foreground">Aggregates only. User content is never shown here.</span>
      </div>
      {!d ? <Skeleton className="h-64" /> : (
        <>
          <section aria-label="Users" className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="Users" value={d.users.total} />
            <Stat label="Active" value={d.users.active} hint="signed in or used a feature" />
            <Stat label="New" value={d.users.new} />
            <Stat label="Suspended" value={d.users.suspended} />
            <Stat label="AI cost (est.)" value={usd(d.ai_by_provider.reduce((s, p) => s + Number(p.est_cost_usd), 0))}
              hint="local models cost $0" />
          </section>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">AI by feature</CardTitle>
                <CardDescription>Calls, failures and latency per AI purpose.</CardDescription>
              </CardHeader>
              <CardContent className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead><tr><th className={th}>Purpose</th><th className={th}>Calls</th><th className={th}>Failed</th><th className={th}>p50</th><th className={th}>p95</th><th className={th}>Cost</th></tr></thead>
                  <tbody>
                    {d.ai_by_purpose.map((p) => (
                      <tr key={p.purpose} className="border-t">
                        <td className="py-1.5 pr-3">{p.purpose}</td>
                        <td className={td}>{n.format(p.calls)}</td>
                        <td className={td}>{p.failed ? <span className="text-destructive">{p.failed}</span> : 0}</td>
                        <td className={td}>{ms(p.p50_ms)}</td>
                        <td className={td}>{ms(p.p95_ms)}</td>
                        <td className={td}>{usd(p.est_cost_usd)}</td>
                      </tr>
                    ))}
                    {d.ai_by_purpose.length === 0 && (
                      <tr><td colSpan={6} className="py-3 text-muted-foreground">No AI calls in this period.</td></tr>
                    )}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Providers</CardTitle>
                <CardDescription>Health right now; usage in the period.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-3 overflow-x-auto">
                <ul className="flex flex-wrap gap-2 text-sm" aria-label="Provider health">
                  {providers.data?.map((p) => (
                    <li key={p.provider}>
                      <Badge variant={p.ok ? "secondary" : "destructive"} title={p.detail ?? undefined} className="gap-1">
                        {p.ok ? <CheckCircle2 className="size-3" aria-hidden /> : <XCircle className="size-3" aria-hidden />}
                        {p.provider} {p.ok ? "up" : "down"}
                      </Badge>
                    </li>
                  ))}
                </ul>
                <table className="w-full text-sm">
                  <thead><tr><th className={th}>Provider</th><th className={th}>Where</th><th className={th}>Calls</th><th className={th}>Failed</th><th className={th}>p95</th><th className={th}>Cost</th></tr></thead>
                  <tbody>
                    {d.ai_by_provider.map((p) => (
                      <tr key={`${p.provider}-${p.locality}`} className="border-t">
                        <td className="py-1.5 pr-3">{p.provider}</td>
                        <td className="pr-3">{p.locality}</td>
                        <td className={td}>{n.format(p.calls)}</td>
                        <td className={td}>{p.failed}</td>
                        <td className={td}>{ms(p.p95_ms)}</td>
                        <td className={td}>{usd(p.est_cost_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Usage by feature</CardTitle>
                <CardDescription>Metered actions in the period, all users.</CardDescription>
              </CardHeader>
              <CardContent>
                <table className="w-full text-sm">
                  <tbody>
                    {d.usage.map((u) => (
                      <tr key={u.feature} className="border-t first:border-t-0">
                        <td className="py-1.5 pr-3">{u.feature.split("_").join(" ")}</td>
                        <td className={`${td} text-right`}>{n.format(u.count)}</td>
                      </tr>
                    ))}
                    {d.usage.length === 0 && <tr><td className="py-3 text-muted-foreground">Nothing yet.</td></tr>}
                  </tbody>
                </table>
                <p className="mt-3 text-xs text-muted-foreground">
                  Users per plan: {Object.entries(d.users.by_plan).map(([p, c]) => `${p} ${c}`).join(" · ")}
                </p>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Background jobs</CardTitle>
                <CardDescription>Failures in the period; queue right now.</CardDescription>
              </CardHeader>
              <CardContent className="grid gap-3">
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <Stat label="Failed" value={d.jobs.failed} />
                  <Stat label="Running" value={d.jobs.running} />
                  <Stat label="Queued" value={d.jobs.queued} />
                  <Stat label="Stuck" value={d.jobs.stuck} />
                </div>
                {d.jobs.stuck > 0 && (
                  <p className="flex items-center gap-1.5 text-xs text-destructive">
                    <AlertTriangle className="size-3.5" aria-hidden />
                    The worker&apos;s sweeper fails stuck jobs every 10 minutes. Is the worker running?
                  </p>
                )}
                <ul className="grid gap-2 text-sm">
                  {d.jobs.failures_by_kind.map((f) => (
                    <li key={f.kind} className="rounded-lg border p-2">
                      <p className="flex justify-between gap-2">
                        <span className="font-mono text-xs">{f.kind}</span>
                        <span className="tabular-nums">{f.failed}×</span>
                      </p>
                      {f.last_error && <p className="truncate text-xs text-muted-foreground" title={f.last_error}>{f.last_error}</p>}
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          </div>

          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground">Daily AI calls and estimated cost</summary>
            <table className="mt-2 w-full text-sm">
              <thead><tr><th className={th}>Day (UTC)</th><th className={th}>Provider</th><th className={th}>Calls</th><th className={th}>Cost</th></tr></thead>
              <tbody>
                {d.daily_cost.map((r) => (
                  <tr key={`${r.day}-${r.provider}`} className="border-t">
                    <td className="py-1.5 pr-3">{r.day}</td>
                    <td className="pr-3">{r.provider}</td>
                    <td className={td}>{n.format(r.calls)}</td>
                    <td className={td}>{usd(r.est_cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </div>
  );
}
