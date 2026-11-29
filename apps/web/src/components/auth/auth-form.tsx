"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/api/client";
import { useLogin, useRegister } from "@/lib/api/hooks";

// Mirrors backend validation (backend remains the authority).
export const loginSchema = z.object({
  email: z.email("Enter a valid email"),
  password: z.string().min(1, "Password is required"),
});

export const registerSchema = z.object({
  display_name: z.string().trim().min(1, "Name is required").max(100),
  email: z.email("Enter a valid email"),
  password: z
    .string()
    .min(10, "Use at least 10 characters")
    .max(128, "Use at most 128 characters"),
});

type RegisterValues = z.infer<typeof registerSchema>;

/** Only allow same-site relative redirects (prevents open-redirect via ?next=). */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard";
}

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const login = useLogin();
  const register = useRegister();
  const mutation = mode === "login" ? login : register;

  const form = useForm<RegisterValues>({
    resolver: zodResolver(
      (mode === "login" ? loginSchema : registerSchema) as typeof registerSchema,
    ),
    defaultValues: { display_name: "", email: "", password: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    try {
      if (mode === "login") {
        await login.mutateAsync({ email: values.email, password: values.password });
      } else {
        await register.mutateAsync(values);
      }
      router.replace(safeNext(params.get("next")));
    } catch {
      // error is rendered from mutation.error below
    }
  });

  const busy = isSubmitting || mutation.isPending;

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {mutation.error && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{errorMessage(mutation.error)}</AlertDescription>
        </Alert>
      )}

      {mode === "register" && (
        <div className="grid gap-1.5">
          <Label htmlFor="display_name">Name</Label>
          <Input id="display_name" autoComplete="name" aria-invalid={!!errors.display_name}
            {...form.register("display_name")} />
          {errors.display_name && (
            <p className="text-sm text-destructive">{errors.display_name.message}</p>
          )}
        </div>
      )}

      <div className="grid gap-1.5">
        <Label htmlFor="email">Email</Label>
        <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email}
          {...form.register("email")} />
        {errors.email && <p className="text-sm text-destructive">{errors.email.message}</p>}
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="password">Password</Label>
        <Input id="password" type="password"
          autoComplete={mode === "login" ? "current-password" : "new-password"}
          aria-invalid={!!errors.password} {...form.register("password")} />
        {errors.password ? (
          <p className="text-sm text-destructive">{errors.password.message}</p>
        ) : mode === "register" ? (
          <p className="text-xs text-muted-foreground">At least 10 characters.</p>
        ) : null}
        {mode === "login" && (
          <Link href="/forgot-password" className="justify-self-end text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
            Forgot password?
          </Link>
        )}
      </div>

      <Button type="submit" size="lg" disabled={busy} className="mt-1">
        {busy && <Loader2 className="animate-spin" data-icon="inline-start" />}
        {mode === "login" ? "Sign in" : "Create account"}
      </Button>

      <p className="text-center text-sm text-muted-foreground">
        {mode === "login" ? (
          <>No account yet? <Link href="/register" className="font-medium text-foreground underline-offset-4 hover:underline">Create one</Link></>
        ) : (
          <>Already registered? <Link href="/login" className="font-medium text-foreground underline-offset-4 hover:underline">Sign in</Link></>
        )}
      </p>
    </form>
  );
}
