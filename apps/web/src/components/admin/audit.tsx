"use client";

import { Skeleton } from "@/components/ui/skeleton";
import { useAdminAudit } from "@/lib/api/admin";

const th = "py-1.5 pr-3 text-left font-normal text-muted-foreground";

function describe(details: Record<string, unknown>): string {
  const { reason, ...rest } = details;
  const parts = Object.entries(rest)
    .filter(([, v]) => v !== null && v !== undefined)
    .map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : String(v)}`);
  return [reason ? `“${String(reason)}”` : null, ...parts].filter(Boolean).join(" · ");
}

export function AdminAuditPanel() {
  const audit = useAdminAudit();
  if (!audit.data) return <Skeleton className="h-48" />;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr><th className={th}>When</th><th className={th}>Action</th><th className={th}>By</th><th className={th}>Target user</th><th className={th}>Details</th></tr>
        </thead>
        <tbody>
          {audit.data.map((e) => (
            <tr key={e.id} className="border-t align-top">
              <td className="py-1.5 pr-3 text-xs whitespace-nowrap">{new Date(e.created_at).toLocaleString()}</td>
              <td className="pr-3 font-mono text-xs">{e.action}</td>
              <td className="pr-3 text-xs">{e.actor_email ?? (e.action.startsWith("cli.") ? "CLI" : "–")}</td>
              <td className="pr-3 font-mono text-[11px]">{e.target_user_id?.slice(0, 8) ?? "–"}</td>
              <td className="text-xs">{describe(e.details)}</td>
            </tr>
          ))}
          {audit.data.length === 0 && <tr><td colSpan={5} className="py-3 text-muted-foreground">No admin actions yet.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}
