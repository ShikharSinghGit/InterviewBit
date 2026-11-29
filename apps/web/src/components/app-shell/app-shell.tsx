"use client";

import {
  BarChart3,
  BookOpen,
  FileText,
  LayoutDashboard,
  LogOut,
  Mic,
  MessagesSquare,
  Route,
  Settings,
  ShieldCheck,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { useResendVerification } from "@/lib/api/account";
import { ApiError, errorMessage } from "@/lib/api/client";
import { useLogout, useMe } from "@/lib/api/hooks";
import { cn } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: LucideIcon; milestone?: string };

// Future sections are visible (so the product shape is clear) but disabled until built.
export const NAV_ITEMS: NavItem[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/resume", label: "Resume", icon: FileText },
  { href: "/kit", label: "Prep kit", icon: Route },
  { href: "/mentor", label: "AI mentor", icon: BookOpen },
  { href: "/practice", label: "Practice", icon: MessagesSquare },
  { href: "/interview", label: "Mock interview", icon: Mic },
  { href: "/progress", label: "Progress", icon: BarChart3 },
  { href: "/settings", label: "Settings", icon: Settings },
];

function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("");
}

// Shown only to admins. The server enforces access; this just hides the link.
export const ADMIN_ITEM: NavItem = { href: "/admin", label: "Admin", icon: ShieldCheck };

function VerifyEmailBanner() {
  const resend = useResendVerification();
  return (
    <div role="status" className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b bg-muted/60 px-4 py-2 text-sm md:px-8">
      <span>Please verify your email address. We sent you a link when you signed up.</span>
      <button type="button" className="font-medium underline underline-offset-4 disabled:opacity-50"
        disabled={resend.isPending || resend.isSuccess}
        onClick={() => resend.mutate(undefined, {
          onSuccess: (r) => toast.success(r.detail),
          onError: (e) => toast.error(errorMessage(e)),
        })}>
        {resend.isSuccess ? "Link sent" : "Resend link"}
      </button>
    </div>
  );
}

function NavLinks({ pathname, compact = false, admin = false }: { pathname: string; compact?: boolean; admin?: boolean }) {
  return (
    <>
      {(admin ? [...NAV_ITEMS, ADMIN_ITEM] : NAV_ITEMS).map(({ href, label, icon: Icon, milestone }) => {
        const active = pathname === href || pathname.startsWith(`${href}/`);
        const base = cn(
          "flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm whitespace-nowrap",
          compact && "shrink-0",
        );
        if (milestone) {
          return (
            <span key={href} aria-disabled="true" title={`Coming in ${milestone}`}
              className={cn(base, "cursor-not-allowed text-muted-foreground/60")}>
              <Icon className="size-4" aria-hidden />
              {label}
              {!compact && <Badge variant="outline" className="ml-auto text-[10px]">{milestone}</Badge>}
            </span>
          );
        }
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={cn(base, active ? "bg-muted font-medium text-foreground"
              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground")}>
            <Icon className="size-4" aria-hidden />
            {label}
          </Link>
        );
      })}
    </>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const me = useMe();
  const logout = useLogout();

  // Distinguishes "session expired" (come back here after login) from "user signed out".
  const signingOut = useRef(false);
  const unauthenticated = me.error instanceof ApiError && me.error.status === 401;
  useEffect(() => {
    if (unauthenticated && !signingOut.current) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [unauthenticated, pathname, router]);

  async function signOut() {
    signingOut.current = true;
    try {
      await logout.mutateAsync();
    } catch {
      toast.error("Sign-out failed on the server; local session cleared.");
    }
    router.replace("/login");
  }

  if (me.isPending || unauthenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center" aria-busy="true">
        <Skeleton className="h-8 w-48" />
      </div>
    );
  }
  // Only block the UI if we never loaded the user. A transient refetch error (e.g. the API
  // restarting) must not unmount the current page and lose its state.
  if (me.isError && !me.data) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 p-6 text-center">
        <p className="font-medium">Cannot reach the InterviewReady API.</p>
        <p className="text-sm text-muted-foreground">Start the backend and refresh this page.</p>
      </div>
    );
  }

  const user = me.data;
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r bg-sidebar p-3 md:flex">
        <Link href="/dashboard" className="px-2.5 py-2 text-base font-semibold tracking-tight">
          InterviewReady
        </Link>
        <nav aria-label="Main" className="mt-4 flex flex-col gap-0.5">
          <NavLinks pathname={pathname} admin={user.role === "admin"} />
        </nav>
        <p className="mt-auto px-2.5 text-xs text-muted-foreground">Local AI · private by default</p>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b bg-background/90 px-4 backdrop-blur md:px-8">
          <nav aria-label="Main (mobile)" className="flex min-w-0 flex-1 gap-1 overflow-x-auto md:hidden">
            <NavLinks pathname={pathname} compact admin={user.role === "admin"} />
          </nav>
          <div className="hidden flex-1 md:block" />
          <DropdownMenu>
            <DropdownMenuTrigger
              className={cn(buttonVariants({ variant: "ghost" }), "h-9 gap-2 px-1.5")}
              aria-label="Account menu">
              <Avatar className="size-7">
                <AvatarFallback className="text-xs">{initials(user.display_name)}</AvatarFallback>
              </Avatar>
              <span className="hidden text-sm sm:inline">{user.display_name}</span>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuGroup>
                <DropdownMenuLabel>
                  <div className="font-medium text-foreground">{user.display_name}</div>
                  <div className="truncate text-xs font-normal">{user.email}</div>
                </DropdownMenuLabel>
              </DropdownMenuGroup>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => router.push("/settings")}>
                <Settings /> Settings
              </DropdownMenuItem>
              <DropdownMenuItem onClick={signOut}>
                <LogOut /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>
        {!user.email_verified_at && <VerifyEmailBanner />}
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 md:px-8">{children}</main>
      </div>
    </div>
  );
}
