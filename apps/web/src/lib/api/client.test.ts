import { afterEach, describe, expect, it } from "vitest";

import { ApiError, CSRF_HEADER, csrfMiddleware, errorMessage, readCookie, unwrap } from "./client";

function runMiddleware(method: string): Request {
  const request = new Request("http://localhost/api/v1/auth/logout", { method });
  const onRequest = csrfMiddleware.onRequest as (opts: { request: Request }) => Request;
  return onRequest({ request });
}

describe("readCookie", () => {
  it("finds a cookie among several and decodes it", () => {
    expect(readCookie("ir_csrf", "a=1; ir_csrf=abc%3D%3D; b=2")).toBe("abc==");
    expect(readCookie("missing", "a=1")).toBeUndefined();
  });
});

describe("csrfMiddleware", () => {
  afterEach(() => {
    document.cookie = "ir_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("adds the CSRF header to state-changing requests", () => {
    document.cookie = "ir_csrf=token-123";
    expect(runMiddleware("POST").headers.get(CSRF_HEADER)).toBe("token-123");
    expect(runMiddleware("DELETE").headers.get(CSRF_HEADER)).toBe("token-123");
  });

  it("does not add it to safe requests", () => {
    document.cookie = "ir_csrf=token-123";
    expect(runMiddleware("GET").headers.get(CSRF_HEADER)).toBeNull();
  });
});

describe("unwrap", () => {
  it("returns data on success", () => {
    expect(unwrap({ data: { ok: 1 }, response: new Response(null, { status: 200 }) })).toEqual({ ok: 1 });
  });

  it("throws ApiError with problem+json details", () => {
    const run = () =>
      unwrap({
        error: { type: "about:blank#rate_limited", title: "Too many requests", detail: "Slow down" },
        response: new Response(null, { status: 429 }),
      });
    expect(run).toThrow(ApiError);
    try {
      run();
    } catch (e) {
      expect(e).toMatchObject({ status: 429, code: "rate_limited", message: "Slow down" });
    }
  });
});

describe("errorMessage", () => {
  it("formats validation errors and network failures", () => {
    const validation = new ApiError(422, "validation_error", "Invalid request", [
      { loc: ["body", "password"], msg: "too short" },
    ]);
    expect(errorMessage(validation)).toBe("password: too short");
    expect(errorMessage(new TypeError("fetch failed"))).toMatch(/Cannot reach the server/);
  });
});
