"use client";

import { ShieldCheck } from "lucide-react";
import { useState } from "react";

import { AdminAuditPanel } from "@/components/admin/audit";
import { AdminOverviewPanel } from "@/components/admin/overview";
import { AdminUsersPanel } from "@/components/admin/users";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useMe } from "@/lib/api/hooks";

export default function AdminPage() {
  const me = useMe();
  const [tab, setTab] = useState("overview");
  // The API enforces admin access (403); this only avoids rendering an empty console.
  if (me.data && me.data.role !== "admin") {
    return <p className="text-sm text-muted-foreground">This area is for administrators.</p>;
  }
  return (
    <div className="grid gap-6">
      <header className="grid gap-1">
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
          <ShieldCheck className="size-6" aria-hidden /> Admin
        </h1>
        <p className="text-sm text-muted-foreground">
          Platform health, AI cost and accounts. Resumes, chats, answers and recordings are not accessible here.
        </p>
      </header>
      <Tabs value={tab} onValueChange={(v) => setTab(String(v))}>
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="users">Users</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="pt-4"><AdminOverviewPanel /></TabsContent>
        <TabsContent value="users" className="pt-4"><AdminUsersPanel /></TabsContent>
        <TabsContent value="audit" className="pt-4"><AdminAuditPanel /></TabsContent>
      </Tabs>
    </div>
  );
}
