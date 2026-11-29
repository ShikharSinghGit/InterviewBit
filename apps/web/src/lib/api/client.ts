/**
 * Typed API client.
 *
 * Types come from FastAPI's OpenAPI schema (`npm run gen:api` → schema.d.ts), so the backend's
 * Pydantic models are the single source of truth: if a response shape changes, `tsc` fails.
 *
 * Security:
 * - Requests go to the same origin (`/api/...`, proxied to FastAPI by next.config.ts), so the
 *   HttpOnly session cookie is attached automatically and is never readable by JS.
 * - For state-changing methods we copy the readable `ir_csrf` cookie into `X-CSRF-Token`.
 */
import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Me = Schemas["MeResponse"];
export type Job = Schemas["JobOut"];

export const CSRF_COOKIE = "ir_csrf";
export const CSRF_HEADER = "X-CSRF-Token";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export function readCookie(name: string, cookieString: string = globalThis.document?.cookie ?? ""):
  string | undefined {
  for (const part of cookieString.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return undefined;
}

/** RFC 9457 problem details returned by the backend for every error. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly errors?: { loc: (string | number)[]; msg: string }[],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export const csrfMiddleware: Middleware = {
  onRequest({ request }) {
    if (UNSAFE_METHODS.has(request.method.toUpperCase())) {
      const token = readCookie(CSRF_COOKIE);
      if (token) request.headers.set(CSRF_HEADER, token);
    }
    return request;
  },
};

export const api = createClient<paths>({
  // Absolute same-origin base; relative "" breaks `new Request()` outside the browser (tests).
  baseUrl: globalThis.location?.origin ?? "",
  credentials: "same-origin",
  // Late-bound so fetch can be swapped (tests, instrumentation) after the client is created.
  fetch: (request) => globalThis.fetch(request),
});
api.use(csrfMiddleware);

type Problem = { type?: string; title?: string; detail?: string; status?: number;
  errors?: { loc: (string | number)[]; msg: string }[] };

/** Unwraps an openapi-fetch result: returns data or throws ApiError. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.response.ok) return result.data as T;
  const problem = (result.error ?? {}) as Problem;
  const code = problem.type?.split("#")[1] ?? "error";
  throw new ApiError(
    result.response.status,
    code,
    problem.detail ?? problem.title ?? `Request failed (${result.response.status})`,
    problem.errors,
  );
}

/** Human-friendly message for any thrown error (used by forms and toasts). */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422 && error.errors?.length) {
      return error.errors.map((e) => `${String(e.loc.at(-1))}: ${e.msg}`).join("; ");
    }
    return error.message;
  }
  if (error instanceof TypeError) return "Cannot reach the server. Is the API running?";
  return "Something went wrong";
}

export type Resume = Schemas["ResumeOut"];
export type Analysis = Schemas["AnalysisOut"];
export type CandidateSkill = Schemas["CandidateSkillOut"];
export type Goal = Schemas["GoalOut"];
export type GoalInput = Schemas["GoalIn"];
export type UploadResult = Schemas["UploadOut"];

/**
 * Multipart upload. openapi-fetch is JSON-oriented, so uploads use fetch directly, with the
 * same conventions: same-origin cookie, CSRF header, problem+json errors.
 */
export async function uploadResume(file: File): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file);
  const headers = new Headers();
  const csrf = readCookie(CSRF_COOKIE);
  if (csrf) headers.set(CSRF_HEADER, csrf);
  const response = await globalThis.fetch("/api/v1/resumes", {
    method: "POST", body: form, headers, credentials: "same-origin",
  });
  const body = await response.json().catch(() => undefined);
  return unwrap<UploadResult>({ data: body, error: body, response });
}

export type Kit = Schemas["KitOut"];
export type KitSkillT = Schemas["SkillOut"];
export type KitTopicT = Schemas["TopicOut"];
export type KitQuestionT = Schemas["QuestionOut"];
export type KitOp = Schemas["OpsRequest"]["ops"][number];
export type KitVersion = Schemas["VersionOut"];
export type Schedule = Schemas["ScheduleOut"];
export type Proposal = Schemas["ProposalOut"];
export type ProposalCreate = Schemas["ProposalCreate"];
export type Conversation = Schemas["ConversationOut"];
export type MentorMessage = Schemas["MessageOut"];
export type AIPreferences = Schemas["PreferencesOut"];
export type AIPreferencesInput = Schemas["PreferencesIn"];
export type AIUsage = Schemas["UsageOut"];
export type PracticeQuestion = Schemas["PracticeQuestionOut"];
export type AttemptT = Schemas["AttemptOut"];
export type EvaluationT = Schemas["EvaluationOut"];
export type InterviewSessionT = Schemas["SessionOut"];
export type InterviewStart = Schemas["StartIn"];
export type ProgressDashboard = Schemas["DashboardOut"];
export type TopicProgressRow = Schemas["TopicRow"];
export type ReadinessReportT = Schemas["ReportOut"];
