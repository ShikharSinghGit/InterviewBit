import { AppShell } from "@/components/app-shell/app-shell";

/** Authenticated area. The real auth check happens in FastAPI on every API call; the shell
 *  redirects to /login when the session is missing/expired (401). */
export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}
