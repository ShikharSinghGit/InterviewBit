"use client";

import { Loader2, LogOut, ShieldAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { AIPrivacyCard } from "@/components/system/ai-privacy";
import { AIStatusCard } from "@/components/system/ai-status";
import { PlanUsageCard } from "@/components/system/plan-usage";
import { VisualsStatusCard } from "@/components/system/visuals-status";
import { VoiceStatusCard } from "@/components/system/voice-status";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/api/client";
import { useDeleteAccount, useLogout, useMe } from "@/lib/api/hooks";

export default function SettingsPage() {
  const router = useRouter();
  const me = useMe();
  const logoutAll = useLogout(true);
  const deleteAccount = useDeleteAccount();
  const [confirming, setConfirming] = useState(false);
  const [password, setPassword] = useState("");

  async function signOutEverywhere() {
    try {
      await logoutAll.mutateAsync();
      toast.success("Signed out on all devices");
    } finally {
      router.replace("/login");
    }
  }

  async function confirmDelete(e: React.FormEvent) {
    e.preventDefault();
    try {
      await deleteAccount.mutateAsync(password);
      router.replace("/");
    } catch {
      /* rendered below */
    }
  }

  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <p className="mt-1 text-muted-foreground">Account, security and AI configuration.</p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Account</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-1 text-sm">
          <p><span className="text-muted-foreground">Name:</span> {me.data?.display_name}</p>
          <p><span className="text-muted-foreground">Email:</span> {me.data?.email}</p>
          <p><span className="text-muted-foreground">Member since:</span>{" "}
            {me.data && new Date(me.data.created_at).toLocaleDateString()}</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Security</CardTitle>
          <CardDescription>Sessions expire after inactivity and have a fixed maximum lifetime.</CardDescription>
        </CardHeader>
        <CardContent>
          <Button variant="outline" onClick={signOutEverywhere} disabled={logoutAll.isPending}>
            <LogOut data-icon="inline-start" /> Sign out on all devices
          </Button>
        </CardContent>
      </Card>

      <PlanUsageCard />

      <AIStatusCard />

      <AIPrivacyCard />

      <VoiceStatusCard />
      <VisualsStatusCard />

      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-destructive">
            <ShieldAlert className="size-4" aria-hidden /> Delete account
          </CardTitle>
          <CardDescription>
            Permanently deletes your account and all associated data. This cannot be undone.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {!confirming ? (
            <Button variant="destructive" onClick={() => setConfirming(true)}>
              Delete my account…
            </Button>
          ) : (
            <form onSubmit={confirmDelete} className="grid max-w-sm gap-3">
              <div className="grid gap-1.5">
                <Label htmlFor="delete-password">Confirm with your password</Label>
                <Input id="delete-password" type="password" autoComplete="current-password"
                  value={password} onChange={(e) => setPassword(e.target.value)} required />
              </div>
              {deleteAccount.error && (
                <Alert variant="destructive">
                  <AlertDescription>{errorMessage(deleteAccount.error)}</AlertDescription>
                </Alert>
              )}
              <div className="flex gap-2">
                <Button type="submit" variant="destructive" disabled={!password || deleteAccount.isPending}>
                  {deleteAccount.isPending && <Loader2 className="animate-spin" data-icon="inline-start" />}
                  Permanently delete
                </Button>
                <Button type="button" variant="ghost" onClick={() => { setConfirming(false); setPassword(""); }}>
                  Cancel
                </Button>
              </div>
            </form>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
