"use client";

import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useConfirmPasswordReset, useRequestPasswordReset, useVerifyEmail } from "@/lib/api/account";
import { errorMessage } from "@/lib/api/client";

/**
 * Read `?token=` once, then remove it from the address bar (keeps it out of history,
 * screenshots and any later Referer header).
 */
function useOneTimeToken(): string | null {
  const params = useSearchParams();
  const [token] = useState(() => params.get("token"));
  useEffect(() => {
    if (token) window.history.replaceState(null, "", window.location.pathname);
  }, [token]);
  return token;
}

const linkClass = "font-medium text-foreground underline-offset-4 hover:underline";

export function ForgotPasswordForm() {
  const request = useRequestPasswordReset();
  const [email, setEmail] = useState("");
  if (request.isSuccess) {
    return (
      <div className="grid gap-4">
        <Alert><CheckCircle2 /><AlertDescription>{request.data.detail} Check your inbox (and spam folder). The link works for 30 minutes.</AlertDescription></Alert>
        <Link href="/login" className={buttonVariants({ variant: "outline" })}>Back to sign in</Link>
      </div>
    );
  }
  return (
    <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); request.mutate(email); }}>
      <div className="grid gap-1.5">
        <Label htmlFor="reset-email">Email</Label>
        <Input id="reset-email" type="email" autoComplete="email" required value={email}
          onChange={(e) => setEmail(e.target.value)} />
      </div>
      {request.isError && <p className="text-sm text-destructive">{errorMessage(request.error)}</p>}
      <Button type="submit" size="lg" disabled={request.isPending || !email}>
        {request.isPending && <Loader2 className="animate-spin" data-icon="inline-start" />}Send reset link
      </Button>
      <p className="text-center text-sm text-muted-foreground">
        Remembered it? <Link href="/login" className={linkClass}>Sign in</Link>
      </p>
    </form>
  );
}

export function ResetPasswordForm() {
  const token = useOneTimeToken();
  const confirm = useConfirmPasswordReset();
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const mismatch = again.length > 0 && password !== again;
  const tooShort = password.length > 0 && password.length < 10;

  if (!token) {
    return <Alert variant="destructive"><XCircle /><AlertDescription>This page needs the link from your reset email. <Link href="/forgot-password" className={linkClass}>Request a new link</Link>.</AlertDescription></Alert>;
  }
  if (confirm.isSuccess) {
    return (
      <div className="grid gap-4">
        <Alert><CheckCircle2 /><AlertDescription>Your password was changed and you were signed out everywhere.</AlertDescription></Alert>
        <Link href="/login" className={buttonVariants()}>Sign in with your new password</Link>
      </div>
    );
  }
  return (
    <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); if (!mismatch && !tooShort) confirm.mutate({ token, password }); }}>
      <div className="grid gap-1.5">
        <Label htmlFor="new-password">New password</Label>
        <Input id="new-password" type="password" autoComplete="new-password" required minLength={10} maxLength={128}
          value={password} onChange={(e) => setPassword(e.target.value)} aria-invalid={tooShort} />
        <p className="text-xs text-muted-foreground">At least 10 characters.</p>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="new-password-again">Repeat new password</Label>
        <Input id="new-password-again" type="password" autoComplete="new-password" required
          value={again} onChange={(e) => setAgain(e.target.value)} aria-invalid={mismatch} />
        {mismatch && <p className="text-sm text-destructive">The passwords don&apos;t match.</p>}
      </div>
      {confirm.isError && (
        <p className="text-sm text-destructive">
          {errorMessage(confirm.error)} <Link href="/forgot-password" className={linkClass}>Request a new link</Link>
        </p>
      )}
      <Button type="submit" size="lg" disabled={confirm.isPending || !password || mismatch || tooShort}>
        {confirm.isPending && <Loader2 className="animate-spin" data-icon="inline-start" />}Set new password
      </Button>
    </form>
  );
}

export function VerifyEmail() {
  const token = useOneTimeToken();
  const verify = useVerifyEmail();
  const started = useRef(false);
  useEffect(() => {
    if (token && !started.current) { started.current = true; verify.mutate(token); }
  }, [token, verify]);

  if (!token || verify.isError) {
    return (
      <Alert variant="destructive"><XCircle />
        <AlertDescription>
          {token ? errorMessage(verify.error) : "This page needs the link from your verification email."}{" "}
          Sign in and use “Resend link” to get a new one.
        </AlertDescription>
      </Alert>
    );
  }
  if (verify.isSuccess) {
    return (
      <div className="grid gap-4">
        <Alert><CheckCircle2 /><AlertDescription>Your email <strong>{verify.data.email}</strong> is verified.</AlertDescription></Alert>
        <Link href="/dashboard" className={buttonVariants()}>Continue</Link>
      </div>
    );
  }
  return <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Verifying…</p>;
}
