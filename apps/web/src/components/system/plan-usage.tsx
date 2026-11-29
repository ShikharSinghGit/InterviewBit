"use client";

import { Gauge } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { type FeatureUsage, usePlanUsage, WINDOW_LABEL } from "@/lib/api/account";

const dateFmt = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" });

/** The tightest limited window: what the user is most likely to hit next. */
export function bindingWindow(f: FeatureUsage) {
  const limited = f.windows.filter((w) => w.limit !== null && w.limit !== undefined);
  if (limited.length === 0) return null;
  return limited.reduce((a, b) => (a.used / Math.max(1, a.limit!) >= b.used / Math.max(1, b.limit!) ? a : b));
}

export function PlanUsageCard() {
  const usage = usePlanUsage();
  const u = usage.data;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Gauge className="size-4" aria-hidden /> Plan &amp; usage
          {u && <Badge variant="secondary">{u.plan_name}</Badge>}
        </CardTitle>
        <CardDescription>
          {u ? <>Billing period {dateFmt.format(new Date(u.period_start))} – {dateFmt.format(new Date(new Date(u.period_end).getTime() - 1))}. </> : null}
          Limits are checked on the server. No payments are set up; plans are assigned by an admin.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4 text-sm">
        {usage.isPending ? <Skeleton className="h-40" /> : u && (
          <>
            <ul className="grid gap-3 sm:grid-cols-2">
              {u.features.map((f) => {
                const month = f.windows.find((w) => w.window === "month");
                const bind = bindingWindow(f);
                const pct = bind ? Math.min(100, Math.round((bind.used / Math.max(1, bind.limit!)) * 100)) : 0;
                return (
                  <li key={f.feature} className="grid gap-1">
                    <div className="flex items-baseline justify-between gap-2">
                      <span className="capitalize">{f.label}</span>
                      <span className="text-xs tabular-nums text-muted-foreground">
                        {bind ? `${bind.used} / ${bind.limit} ${WINDOW_LABEL[bind.window]}` : "no limit"}
                      </span>
                    </div>
                    <Progress value={pct} aria-label={`${f.label}: ${pct}% of limit`} />
                    {month && bind?.window !== "month" && (
                      <span className="text-xs tabular-nums text-muted-foreground">
                        {month.used}{month.limit != null ? ` / ${month.limit}` : ""} this month
                      </span>
                    )}
                  </li>
                );
              })}
            </ul>
            {u.providers.length > 0 && (
              <div className="grid gap-1">
                <p className="font-medium">AI calls this period</p>
                <table className="text-xs">
                  <thead className="text-left text-muted-foreground">
                    <tr><th className="py-1 font-normal">Provider</th><th className="font-normal">Where</th><th className="text-right font-normal">Calls</th><th className="text-right font-normal">Est. cost</th></tr>
                  </thead>
                  <tbody className="tabular-nums">
                    {u.providers.map((p) => (
                      <tr key={`${p.provider}-${p.locality}`} className="border-t">
                        <td className="py-1">{p.provider}</td><td>{p.locality}</td>
                        <td className="text-right">{p.calls}{p.failed ? ` (${p.failed} failed)` : ""}</td>
                        <td className="text-right">${Number(p.est_cost_usd).toFixed(4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
