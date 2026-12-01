import type { z } from "zod";
import type { createProviderSession } from "./auth/provider";

export type ApiRequest<T> = Readonly<{
  path: string;
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  json?: unknown;
  multipart?: FormData;
  responseType?: "image" | "csv" | "json";
  schema: z.ZodType<T>;
  signal?: AbortSignal;
  cache?: RequestCache;
}>;
export class ApiFailure extends Error {
  constructor(
    readonly kind: "cancelled" | "unavailable" | "unauthenticated" | "http" | "contract",
    readonly status?: number,
    readonly code?: string,
    readonly retryAfter = 1,
  ) {
    super(`api_${kind}`);
    this.name = "ApiFailure";
  }
}
type Wiring = {
  readCredential: ReturnType<typeof createProviderSession>["readCredential"];
  reconcile: (
    credential: Awaited<ReturnType<ReturnType<typeof createProviderSession>["readCredential"]>>,
  ) => void;
  isCurrent: (revision?: number) => boolean;
  signal?: AbortSignal;
};
const errorCodes: Record<number, readonly string[]> = {
  400: ["invalid_request"],
  401: ["authentication_required", "invalid_token", "recent_auth_required", "mfa_required"],
  403: ["forbidden", "insufficient_ledger_role", "account_deleted", "not_invited"],
  404: ["not_found"],
  409: [
    "preference_conflict",
    "last_owner",
    "provisioning_state_conflict",
    "reimbursement_conflict",
    "relation_conflict",
    "transaction_relations_conflict",
    "transaction_voided",
    "transaction_state_conflict",
    "allocation_state_conflict",
    "report_state_conflict",
    "monthly_target_conflict",
    "monthly_target_state_conflict",
    "duplicate_evidence_file",
    "evidence_bundle_not_reorderable",
    "evidence_bundle_busy",
  ],
  413: [
    "request_body_too_large",
    "evidence_file_too_large",
    "evidence_bundle_too_large",
    "evidence_file_count_exceeded",
  ],
  415: ["unsupported_media_type", "unsupported_evidence_type"],
  422: [
    "confirmation_mismatch",
    "validation_error",
    "allocation_total_mismatch",
    "allocation_category_ineligible",
    "payment_method_ineligible",
    "invalid_evidence_file",
    "invalid_reimbursement",
    "invalid_relation",
    "refund_limit_exceeded",
    "reimbursement_limit_exceeded",
  ],
  429: ["rate_limited"],
  500: ["internal_error"],
  503: [
    "rate_limit_unavailable",
    "identity_provider_unavailable",
    "provisioning_unavailable",
    "category_unavailable",
    "preference_unavailable",
    "merchant_unavailable",
    "payment_method_unavailable",
    "authorization_unavailable",
    "transaction_unavailable",
    "report_unavailable",
    "monthly_target_unavailable",
    "evidence_upload_unavailable",
    "evidence_unavailable",
  ],
};

export async function requestApi<T>(request: ApiRequest<T>, wiring: Wiring): Promise<T> {
  const pathname = request.path.split("?")[0];
  if (
    !pathname.startsWith("/api/v1/") ||
    /[%\\#]/.test(pathname) ||
    request.path.includes("#") ||
    pathname.includes("//") ||
    pathname.split("/").some((part) => part === "." || part === "..") ||
    new URL(request.path, "https://greenapple.invalid").pathname !== pathname
  ) {
    throw new ApiFailure("contract");
  }
  const controller = new AbortController();
  let finished = false;
  let boundRevision: number | undefined;
  let rejectStop!: (failure: ApiFailure) => void;
  const stopped = new Promise<never>((_, reject) => {
    rejectStop = reject;
  });
  const cancel = () => {
    controller.abort();
    rejectStop(new ApiFailure("cancelled"));
  };
  const timer = setTimeout(
    () => {
      finished = true;
      controller.abort();
      rejectStop(new ApiFailure("unavailable"));
      // PEI-034 preprocesses up to 20 files inline; never replay an uncertain upload.
    },
    request.multipart
      ? 8 * 60_000
      : request.method === "POST" && /^\/api\/v1\/ledgers\/[^/]+\/proposals$/.test(pathname)
        ? 70_000 // Allow the semantic wrapper's 60-second deadline to return its sanitized response.
        : request.responseType === "csv" || request.responseType === "json"
          ? 70_000
          : 20_000,
  );
  const signals = [request.signal, wiring.signal].filter(
    (signal): signal is AbortSignal => !!signal,
  );
  for (const signal of signals) {
    signal.addEventListener("abort", cancel, { once: true });
    if (signal.aborted) cancel();
  }
  function check() {
    if (finished || controller.signal.aborted || !wiring.isCurrent(boundRevision))
      throw new ApiFailure("cancelled");
  }
  async function run(): Promise<T> {
    check();
    const credential = await wiring.readCredential();
    check();
    wiring.reconcile(credential);
    check();
    if (!credential) throw new ApiFailure("unauthenticated");
    boundRevision = credential.revision;
    check();
    if (request.multipart && request.json !== undefined) throw new ApiFailure("contract");
    const headers: Record<string, string> = {
      Authorization: `Bearer ${credential.accessToken}`,
      Accept:
        request.responseType === "image"
          ? "image/jpeg, image/webp"
          : request.responseType === "csv"
            ? "text/csv"
            : "application/json",
    };
    let body: string | FormData | undefined = request.multipart;
    if (request.json !== undefined) {
      try {
        body = JSON.stringify(request.json);
      } catch {
        throw new ApiFailure("contract");
      }
      headers["Content-Type"] = "application/json";
    }
    const response = await fetch(request.path, {
      method: request.method ?? "GET",
      headers,
      body,
      signal: controller.signal,
      // Same-origin cookies are sent only so Cloudflare Access (public hostname) admits
      // the call; the backend authenticates the Bearer token alone and reads no cookies.
      credentials: "same-origin",
      redirect: "error",
      referrerPolicy: "no-referrer",
      ...(pathname === "/api/v1/me"
        ? { cache: "no-store" }
        : request.cache
          ? { cache: request.cache }
          : {}),
    });
    check();
    if (response.redirected) throw new ApiFailure("contract");
    let payload: unknown;
    try {
      payload =
        response.status === 204
          ? undefined
          : response.ok && request.responseType
            ? await readBlob(response, check, request.responseType)
            : await response.json();
    } catch {
      check();
      throw new ApiFailure("contract");
    }
    check();
    const latest = await wiring.readCredential();
    check();
    wiring.reconcile(latest);
    check();
    if (!latest || latest.revision !== boundRevision || latest.principal !== credential.principal)
      throw new ApiFailure("cancelled");
    if (response.ok) {
      const parsed = request.schema.safeParse(payload);
      if (!parsed.success) throw new ApiFailure("contract");
      check();
      return parsed.data;
    }
    if (
      !payload ||
      typeof payload !== "object" ||
      !("error" in payload) ||
      !payload.error ||
      typeof payload.error !== "object"
    )
      throw new ApiFailure("contract");
    const error = payload.error;
    if (
      !("code" in error) ||
      typeof error.code !== "string" ||
      !("message" in error) ||
      typeof error.message !== "string" ||
      !("details" in error) ||
      !error.details ||
      typeof error.details !== "object" ||
      Array.isArray(error.details)
    )
      throw new ApiFailure("contract");
    const code = errorCodes[response.status]?.includes(error.code) ? error.code : undefined;
    const header = response.headers.get("Retry-After");
    const seconds = header && /^[0-9]+$/.test(header) ? Number(header) : 0;
    const maximumRetry = response.status === 429 ? 86400 : 30;
    const retryAfter =
      Number.isSafeInteger(seconds) && seconds >= 1 && seconds <= maximumRetry ? seconds : 1;
    throw new ApiFailure(
      response.status === 503 ? "unavailable" : "http",
      response.status,
      code,
      retryAfter,
    );
  }
  try {
    return await Promise.race([run(), stopped]);
  } catch (error) {
    if (error instanceof ApiFailure) throw error;
    if (finished || controller.signal.aborted || !wiring.isCurrent(boundRevision))
      throw new ApiFailure("cancelled");
    throw new ApiFailure("unavailable");
  } finally {
    finished = true;
    clearTimeout(timer);
    for (const signal of signals) signal.removeEventListener("abort", cancel);
    controller.abort();
  }
}

async function readBlob(
  response: Response,
  check: () => void,
  responseType: NonNullable<ApiRequest<Blob>["responseType"]>,
): Promise<Blob> {
  const type = response.headers.get("Content-Type")?.split(";")[0].trim();
  const length = response.headers.get("Content-Length");
  const isImage = responseType === "image";
  const maximum = (isImage ? 20 : 32) * 1024 * 1024;
  if (
    (isImage
      ? type !== "image/jpeg" && type !== "image/webp"
      : type !== (responseType === "csv" ? "text/csv" : "application/json")) ||
    (!isImage &&
      (!/^attachment(?:;|$)/i.test(response.headers.get("Content-Disposition") ?? "") ||
        !response.headers
          .get("Cache-Control")
          ?.split(",")
          .some((directive) => directive.trim().toLowerCase() === "no-store"))) ||
    !response.body ||
    (length !== null &&
      (!/^[0-9]+$/.test(length) ||
        !Number.isSafeInteger(Number(length)) ||
        Number(length) > maximum))
  )
    throw new ApiFailure("contract");
  const reader = response.body.getReader();
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  const head = new Uint8Array(12);
  let size = 0;
  try {
    while (true) {
      const chunk = await reader.read();
      check();
      if (chunk.done) break;
      if (size < head.length) head.set(chunk.value.subarray(0, head.length - size), size);
      size += chunk.value.byteLength;
      if (size > maximum) throw new ApiFailure("contract");
      chunks.push(new Uint8Array(chunk.value));
    }
  } finally {
    void reader.cancel().catch(() => {});
  }
  if (size === 0 || (length !== null && size !== Number(length))) throw new ApiFailure("contract");
  const blob = new Blob(chunks, { type });
  // Stored copies are JPEG; WEBP remains only for receipts not yet converted.
  const matches =
    type === "image/jpeg"
      ? [255, 216, 255].every((byte, index) => head[index] === byte)
      : [82, 73, 70, 70].every((byte, index) => head[index] === byte) &&
        [87, 69, 66, 80].every((byte, index) => head[index + 8] === byte);
  if (isImage && !matches) throw new ApiFailure("contract");
  return blob;
}
