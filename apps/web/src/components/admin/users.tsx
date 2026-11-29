"use client";

import { Search } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { WINDOW_LABEL } from "@/lib/api/account";
import { useAdminAction, useAdminPlans, useAdminUser, useAdminUsers } from "@/lib/api/admin";

const selectClass = "h-8 rounded-lg border bg-transparent px-2 text-sm";
const th = "py-1.5 pr-3 text-left font-normal text-muted-foreground";
const WINDOWS = ["minute", "hour", "day", "month"] as const;
const dt = (s: string | null | undefined) => (s ? new Date(s).toLocaleString() : "–");

export function AdminUsersPanel() {
  const [q, setQ] = useState("");
  const [plan, setPlan] = useState("");
  const [status, setStatus] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const users = useAdminUsers(q, plan, status, offset);
  const plans = useAdminPlans();
  const page = users.data;

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="pointer-events-none absolute top-2 left-2 size-4 text-muted-foreground" aria-hidden />
          <Input aria-label="Search users by email or name" placeholder="Email or name" className="h-8 w-60 pl-8"
            value={q} onChange={(e) => { setQ(e.target.value); setOffset(0); }} />
        </div>
        <select aria-label="Filter by plan" className={selectClass} value={plan}
          onChange={(e) => { setPlan(e.target.value); setOffset(0); }}>
          <option value="">All plans</option>
          {plans.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label="Filter by status" className={selectClass} value={status}
          onChange={(e) => { setStatus(e.target.value); setOffset(0); }}>
          <option value="">Any status</option>
          <option value="active">Active</option>
          <option value="suspended">Suspended</option>
        </select>
        {page && <span className="text-xs text-muted-foreground">{page.total} user(s)</span>}
      </div>

      {!page ? <Skeleton className="h-48" /> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr>
                <th className={th}>Email</th><th className={th}>Plan</th><th className={th}>Status</th>
                <th className={th}>Metered actions (period)</th><th className={th}>AI calls</th><th className={th}>Last sign-in</th><th className={th}><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((u) => (
                <tr key={u.id} className="border-t">
                  <td className="py-1.5 pr-3">
                    <span className="block max-w-56 truncate">{u.email}</span>
                    <span className="text-xs text-muted-foreground">{u.display_name}{u.role === "admin" && " · admin"}{!u.email_verified && " · unverified"}</span>
                  </td>
                  <td className="pr-3">{u.plan}</td>
                  <td className="pr-3">{u.is_active ? "active" : <Badge variant="destructive">suspended</Badge>}</td>
                  <td className="pr-3 tabular-nums">{u.usage_this_period}</td>
                  <td className="pr-3 tabular-nums">{u.ai_calls_this_period}</td>
                  <td className="pr-3 text-xs">{dt(u.last_login_at)}</td>
                  <td><Button size="xs" variant="outline" onClick={() => setSelected(u.id)} aria-label={`Manage ${u.email}`}>Manage</Button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-2 flex gap-2">
            <Button size="sm" variant="outline" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 25))}>Previous</Button>
            <Button size="sm" variant="outline" disabled={offset + 25 >= page.total} onClick={() => setOffset(offset + 25)}>Next</Button>
          </div>
        </div>
      )}
      <UserDialog userId={selected} onClose={() => setSelected(null)} />
    </div>
  );
}

function UserDialog({ userId, onClose }: { userId: string | null; onClose: () => void }) {
  const user = useAdminUser(userId);
  const plans = useAdminPlans();
  const action = useAdminAction(userId ?? "");
  const [reason, setReason] = useState("");
  const [plan, setPlan] = useState("");
  const [ovFeature, setOvFeature] = useState("");
  const [ovWindow, setOvWindow] = useState<(typeof WINDOWS)[number]>("day");
  const [ovLimit, setOvLimit] = useState("");
  const u = user.data;
  const isAdmin = u?.role === "admin";
  const reasonOk = reason.trim().length >= 3;
  const run = (a: Parameters<typeof action.mutate>[0]) => action.mutate(a, { onSuccess: () => setReason("") });

  return (
    <Dialog open={Boolean(userId)} onOpenChange={(o) => { if (!o) { onClose(); setReason(""); setPlan(""); } }}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{u?.email ?? "User"}</DialogTitle>
          <DialogDescription>
            Account metadata and usage only. Every change requires a reason and is written to the audit log.
          </DialogDescription>
        </DialogHeader>
        {!u ? <Skeleton className="h-40" /> : (
          <div className="grid gap-4 text-sm">
            <p className="text-muted-foreground">
              {u.display_name} · plan <strong className="text-foreground">{u.plan}</strong> · {u.is_active ? "active" : "suspended"} ·
              joined {dt(u.created_at)} · email {u.email_verified ? "verified" : "unverified"}
            </p>
            {isAdmin && <p className="rounded-lg border p-2 text-xs">Admin accounts can only be changed with the CLI (<code>python -m app.cli admin revoke</code>).</p>}

            <div className="grid gap-1.5">
              <Label htmlFor="admin-reason">Reason (required for any change)</Label>
              <Input id="admin-reason" value={reason} maxLength={300} placeholder="e.g. support ticket #123"
                onChange={(e) => setReason(e.target.value)} disabled={isAdmin} />
            </div>

            <div className="flex flex-wrap items-end gap-2">
              <div className="grid gap-1.5">
                <Label htmlFor="admin-plan">Plan</Label>
                <select id="admin-plan" className={selectClass} value={plan || u.plan} disabled={isAdmin}
                  onChange={(e) => setPlan(e.target.value)}>
                  {plans.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </div>
              <Button size="sm" disabled={isAdmin || !reasonOk || !plan || plan === u.plan || action.isPending}
                onClick={() => run({ kind: "plan", plan, reason })}>Change plan</Button>
              <span className="flex-1" />
              {u.is_active ? (
                <Button size="sm" variant="destructive" disabled={isAdmin || !reasonOk || action.isPending}
                  onClick={() => window.confirm(`Suspend ${u.email}? They are signed out immediately.`) && run({ kind: "suspend", reason })}>
                  Suspend account
                </Button>
              ) : (
                <Button size="sm" variant="outline" disabled={!reasonOk || action.isPending}
                  onClick={() => run({ kind: "reactivate", reason })}>Reactivate account</Button>
              )}
            </div>

            <div className="grid gap-2">
              <p className="font-medium">Usage this period</p>
              <table className="w-full text-xs">
                <tbody>
                  {u.features.map((f) => (
                    <tr key={f.feature} className="border-t">
                      <td className="py-1 pr-2">{f.label}</td>
                      <td className="tabular-nums">
                        {f.windows.map((w) => `${w.used}${w.limit != null ? `/${w.limit}` : ""} ${WINDOW_LABEL[w.window]}`).join(" · ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="grid gap-2">
              <p className="font-medium">Quota overrides</p>
              {u.overrides.length === 0 ? <p className="text-xs text-muted-foreground">None: plan limits apply.</p> : (
                <ul className="grid gap-1 text-xs">
                  {u.overrides.map((o) => (
                    <li key={`${o.feature}-${o.window}`} className="flex items-center gap-2 rounded border p-1.5">
                      <span className="flex-1">{o.feature} {WINDOW_LABEL[o.window]}: <strong>{o.limit ?? "unlimited"}</strong> <span className="text-muted-foreground">({o.reason})</span></span>
                      <Button size="xs" variant="ghost" disabled={!reasonOk || action.isPending}
                        onClick={() => run({ kind: "clear", feature: o.feature, window: o.window as (typeof WINDOWS)[number], reason })}>Remove</Button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex flex-wrap items-end gap-2">
                <select aria-label="Override feature" className={selectClass} value={ovFeature} disabled={isAdmin}
                  onChange={(e) => setOvFeature(e.target.value)}>
                  <option value="">Feature…</option>
                  {u.features.map((f) => <option key={f.feature} value={f.feature}>{f.label}</option>)}
                </select>
                <select aria-label="Override window" className={selectClass} value={ovWindow} disabled={isAdmin}
                  onChange={(e) => setOvWindow(e.target.value as (typeof WINDOWS)[number])}>
                  {WINDOWS.map((w) => <option key={w} value={w}>{WINDOW_LABEL[w]}</option>)}
                </select>
                <Input aria-label="Override limit (empty = unlimited)" placeholder="limit (empty = unlimited)" className="h-8 w-48"
                  inputMode="numeric" value={ovLimit} disabled={isAdmin} onChange={(e) => setOvLimit(e.target.value.replace(/\D/g, ""))} />
                <Button size="sm" variant="outline" disabled={isAdmin || !reasonOk || !ovFeature || action.isPending}
                  onClick={() => run({ kind: "override", feature: ovFeature, window: ovWindow, limit: ovLimit === "" ? null : Number(ovLimit), reason })}>
                  Set override
                </Button>
              </div>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
