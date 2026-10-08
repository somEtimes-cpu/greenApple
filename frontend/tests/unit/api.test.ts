import { z } from "zod";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiFailure, requestApi } from "../../lib/api";

const credential = { accessToken: "access-private-sentinel", principal: "hint", revision: 1, expiresAt: Date.now() + 3600_000 };
const schema = z.strictObject({ ok: z.boolean() });
const options = { path: "/api/v1/me", schema };
let current = true;
let revision = 1;
const readCredential = vi.fn();
const wiring = { readCredential, reconcile: vi.fn(), isCurrent: (value?: number) => current && (value === undefined || value === revision) };

function gate<T>() {
  let resolve!: (value: T) => void; let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
beforeEach(() => {
  current = true; revision = 1;
  readCredential.mockResolvedValue(credential);
  vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => Response.json({ ok: true })));
});
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

test("exact current Bearer and JSON policy; me no-store is not universal", async () => {
  await requestApi(options, wiring);
  const init = vi.mocked(fetch).mock.calls[0][1]!;
  expect(JSON.stringify(init.headers) === JSON.stringify({ Authorization: `Bearer ${credential.accessToken}`, Accept: "application/json" })).toBe(true);
  expect(init).toMatchObject({ credentials: "omit", redirect: "error", referrerPolicy: "no-referrer", cache: "no-store" });
  await requestApi({ ...options, path: "/api/v1/later", method: "POST", json: { synthetic: true } }, wiring);
  const mutation = vi.mocked(fetch).mock.calls[1][1]!;
  expect(mutation.body).toBe('{"synthetic":true}');
  expect(JSON.stringify(mutation.headers) === JSON.stringify({ Authorization: `Bearer ${credential.accessToken}`, Accept: "application/json", "Content-Type": "application/json" })).toBe(true);
  expect(mutation.cache).toBeUndefined();
});

test("absent credential and cancelled owner make zero requests", async () => {
  readCredential.mockResolvedValueOnce(null);
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "unauthenticated" });
  current = false;
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "cancelled" });
  expect(fetch).not.toHaveBeenCalled();
});

test.each(["https://other.invalid/api/v1/me", "//other.invalid/api/v1/me", "/api/v1/../me", "/api/v1/%2e%2e/me", "/api/v1/%252e%252e/me", "/api/v1/\\other", "/api/v1//other", "/api/v1/me#fragment", "/api/v10/me", "/api/v1/\t../me", "/api/v1/\n../me"])("rejects unsafe path (case %#)", async (path) => {
  await expect(requestApi({ ...options, path }, wiring)).rejects.toMatchObject({ kind: "contract" });
  expect(fetch).not.toHaveBeenCalled();
});

test.each(["credential", "fetch", "json"] as const)("deadline includes %s waiting and fences late completion", async (phase) => {
  vi.useFakeTimers();
  const pending = gate<unknown>();
  if (phase === "credential") readCredential.mockReturnValueOnce(pending.promise);
  if (phase === "fetch") vi.mocked(fetch).mockReturnValueOnce(pending.promise as Promise<Response>);
  if (phase === "json") vi.mocked(fetch).mockResolvedValueOnce({ ok: true, redirected: false, status: 200, json: () => pending.promise } as Response);
  const result = requestApi(options, wiring).catch((error: unknown) => error);
  await vi.advanceTimersByTimeAsync(20_000);
  expect(await result).toMatchObject({ kind: "unavailable" });
  pending.resolve(phase === "credential" ? credential : phase === "fetch" ? Response.json({ ok: true }) : { ok: true });
  await vi.advanceTimersByTimeAsync(0);
  expect(vi.getTimerCount()).toBe(0);
  if (phase === "credential") expect(fetch).not.toHaveBeenCalled();
});

test("ignored abort and superseded response are silent cancellation", async () => {
  const pending = gate<Response>(); vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  const controller = new AbortController();
  const result = requestApi({ ...options, signal: controller.signal }, wiring).catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  controller.abort();
  expect(await result).toMatchObject({ kind: "cancelled" });
  pending.resolve(Response.json({ ok: true }));
});

test.each([400, 401, 403, 404, 409, 500, 503])("safe HTTP classification, no replay for %i", async (status) => {
  const codes: Record<number, string> = { 400: "invalid_request", 401: "invalid_token", 403: "forbidden", 404: "not_found", 409: "provisioning_state_conflict", 500: "internal_error", 503: "identity_provider_unavailable" };
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ error: { code: codes[status], message: "access-private-sentinel", details: { private: "refresh-private-sentinel" } } }, { status }));
  const result = await requestApi({ ...options, method: "POST", json: {} }, wiring).catch((error: unknown) => error);
  expect(result).toMatchObject({ status, code: codes[status], kind: status === 503 ? "unavailable" : "http" });
  expect(String(result).includes("private-sentinel")).toBe(false);
  expect(Object.hasOwn(result as object, "cause")).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(1);
});

test.each([[null, 1], ["bad-private-sentinel", 1], ["0", 1], ["31", 1], ["30", 30], ["2", 2]])("bounded retry-after (case %#)", async (header, expected) => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ error: { code: "provisioning_unavailable", message: "safe", details: {} } }, { status: 503, headers: header ? { "Retry-After": header } : {} }));
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ retryAfter: expected, code: "provisioning_unavailable" });
});

test.each(["malformed", "invalid_success", "invalid_error", "network", "redirect"])("contract/network failures discard raw values (case %#)", async (scenario) => {
  if (scenario === "malformed") vi.mocked(fetch).mockResolvedValueOnce(new Response("private-sentinel"));
  if (scenario === "invalid_success") vi.mocked(fetch).mockResolvedValueOnce(Response.json({ secret: "private-sentinel" }));
  if (scenario === "invalid_error") vi.mocked(fetch).mockResolvedValueOnce(Response.json({ private: "private-sentinel" }, { status: 401 }));
  if (scenario === "network") vi.mocked(fetch).mockRejectedValueOnce(new Error("access-private-sentinel"));
  if (scenario === "redirect") vi.mocked(fetch).mockResolvedValueOnce({ redirected: true, ok: true } as Response);
  const error = await requestApi(options, wiring).catch((value: unknown) => value);
  expect(error instanceof ApiFailure).toBe(true);
  expect(String(error).includes("private-sentinel")).toBe(false);
  expect(Object.hasOwn(error as object, "cause")).toBe(false);
});

test("revision changes during final reconciliation make success and 401 inert", async () => {
  for (const status of [200, 401]) {
    revision = 1;
    vi.mocked(fetch).mockResolvedValueOnce(Response.json(status === 200 ? { ok: true } : { error: { code: "invalid_token", message: "safe", details: {} } }, { status }));
    readCredential.mockResolvedValueOnce(credential).mockImplementationOnce(async () => { revision = 2; return { ...credential, revision }; });
    await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "cancelled" });
  }
});

test("API cancellation removes caller listeners without logging exception values", async () => {
  const controller = new AbortController();
  const remove = vi.spyOn(controller.signal, "removeEventListener");
  const pending = gate<Response>(); vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  const result = requestApi({ ...options, signal: controller.signal }, wiring).catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  controller.abort(new Error("access-private-sentinel"));
  const failure = await result;
  expect(failure).toMatchObject({ kind: "cancelled" });
  expect(String(failure).includes("private-sentinel")).toBe(false);
  expect(remove).toHaveBeenCalledWith("abort", expect.any(Function));
  pending.resolve(Response.json({ ok: true }));
});

test.each([
  [403, "insufficient_ledger_role"], [409, "transaction_voided"], [409, "transaction_state_conflict"],
  [409, "allocation_state_conflict"], [413, "request_body_too_large"], [415, "unsupported_media_type"],
  [422, "validation_error"], [422, "allocation_total_mismatch"], [422, "allocation_category_ineligible"],
  [422, "payment_method_ineligible"], [503, "category_unavailable"], [503, "payment_method_unavailable"],
  [503, "authorization_unavailable"], [503, "transaction_unavailable"],
] as const)("resource error classification stays fixed (case %#)", async (status, code) => {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ error: { code, message: "private-sentinel", details: { unsafe: "private-sentinel" } } }, { status }));
  const result = await requestApi(options, wiring).catch((error: unknown) => error);
  expect(result instanceof ApiFailure && result.code === code && result.status === status).toBe(true);
  expect(String(result).includes("private-sentinel")).toBe(false);
});
