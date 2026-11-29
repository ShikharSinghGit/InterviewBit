import { NextResponse, type NextRequest } from "next/server";

/**
 * Optimistic route guard: if there is no session cookie at all, skip rendering the app shell
 * and go straight to /login. This is a UX optimisation only. The real check is FastAPI
 * validating the session on every API call (a stale cookie still gets a 401 there).
 *
 * Auth pages are deliberately NOT redirected when a cookie exists: a stale cookie would
 * otherwise cause a /login ⇄ /dashboard redirect loop.
 */
const SESSION_COOKIE = "ir_session";

export function proxy(request: NextRequest) {
  if (!request.cookies.has(SESSION_COOKIE)) {
    const url = new URL("/login", request.url);
    url.searchParams.set("next", request.nextUrl.pathname);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/dashboard/:path*", "/settings/:path*", "/resume/:path*", "/kit/:path*",
    "/mentor/:path*", "/practice/:path*", "/interview/:path*", "/progress/:path*"],
};
