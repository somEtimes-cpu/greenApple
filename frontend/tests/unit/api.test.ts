import { z } from "zod";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiFailure, requestApi } from "../../lib/api";

const credential = {
  accessToken: "access-private-sentinel",
  principal: "hint",
  revision: 1,
  expiresAt: Date.now() + 3600_000,
};
const schema = z.strictObject({ ok: z.boolean() });
const options = { path: "/api/v1/me", schema };
let current = true;
let revision = 1;
const readCredential = vi.fn();
const wiring = {
  readCredential,
  reconcile: vi.fn(),
  isCurrent: (value?: number) => current && (value === undefined || value === revision),
};

function gate<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
beforeEach(() => {
  current = true;
  revision = 1;
  readCredential.mockResolvedValue(credential);
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation(async () => Response.json({ ok: true })),
  );
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("exact current Bearer and JSON policy; me no-store is not universal", async () => {
  await requestApi(options, wiring);
  const init = vi.mocked(fetch).mock.calls[0][1]!;
  expect(
    JSON.stringify(init.headers) ===
      JSON.stringify({
        Authorization: `Bearer ${credential.accessToken}`,
        Accept: "application/json",
      }),
  ).toBe(true);
  expect(init).toMatchObject({
    credentials: "same-origin",
    redirect: "error",
    referrerPolicy: "no-referrer",
    cache: "no-store",
  });
  await requestApi(
    { ...options, path: "/api/v1/later", method: "POST", json: { synthetic: true } },
    wiring,
  );
  const mutation = vi.mocked(fetch).mock.calls[1][1]!;
  expect(mutation.body).toBe('{"synthetic":true}');
  expect(
    JSON.stringify(mutation.headers) ===
      JSON.stringify({
        Authorization: `Bearer ${credential.accessToken}`,
        Accept: "application/json",
        "Content-Type": "application/json",
      }),
  ).toBe(true);
  expect(mutation.cache).toBeUndefined();
});

test("absent credential and cancelled owner make zero requests", async () => {
  readCredential.mockResolvedValueOnce(null);
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "unauthenticated" });
  current = false;
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "cancelled" });
  expect(fetch).not.toHaveBeenCalled();
});

test.each([
  "https://other.invalid/api/v1/me",
  "//other.invalid/api/v1/me",
  "/api/v1/../me",
  "/api/v1/%2e%2e/me",
  "/api/v1/%252e%252e/me",
  "/api/v1/\\other",
  "/api/v1//other",
  "/api/v1/me#fragment",
  "/api/v10/me",
  "/api/v1/\t../me",
  "/api/v1/\n../me",
])("rejects unsafe path (case %#)", async (path) => {
  await expect(requestApi({ ...options, path }, wiring)).rejects.toMatchObject({
    kind: "contract",
  });
  expect(fetch).not.toHaveBeenCalled();
});

test.each(["credential", "fetch", "json"] as const)(
  "deadline includes %s waiting and fences late completion",
  async (phase) => {
    vi.useFakeTimers();
    const pending = gate<unknown>();
    if (phase === "credential") readCredential.mockReturnValueOnce(pending.promise);
    if (phase === "fetch")
      vi.mocked(fetch).mockReturnValueOnce(pending.promise as Promise<Response>);
    if (phase === "json")
      vi.mocked(fetch).mockResolvedValueOnce({
        ok: true,
        redirected: false,
        status: 200,
        json: () => pending.promise,
      } as Response);
    const result = requestApi(options, wiring).catch((error: unknown) => error);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await result).toMatchObject({ kind: "unavailable" });
    pending.resolve(
      phase === "credential"
        ? credential
        : phase === "fetch"
          ? Response.json({ ok: true })
          : { ok: true },
    );
    await vi.advanceTimersByTimeAsync(0);
    expect(vi.getTimerCount()).toBe(0);
    if (phase === "credential") expect(fetch).not.toHaveBeenCalled();
  },
);

test("ignored abort and superseded response are silent cancellation", async () => {
  const pending = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  const controller = new AbortController();
  const result = requestApi({ ...options, signal: controller.signal }, wiring).catch(
    (error: unknown) => error,
  );
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  controller.abort();
  expect(await result).toMatchObject({ kind: "cancelled" });
  pending.resolve(Response.json({ ok: true }));
});

test.each([400, 401, 403, 404, 409, 500, 503])(
  "safe HTTP classification, no replay for %i",
  async (status) => {
    const codes: Record<number, string> = {
      400: "invalid_request",
      401: "invalid_token",
      403: "forbidden",
      404: "not_found",
      409: "provisioning_state_conflict",
      500: "internal_error",
      503: "identity_provider_unavailable",
    };
    vi.mocked(fetch).mockResolvedValueOnce(
      Response.json(
        {
          error: {
            code: codes[status],
            message: "access-private-sentinel",
            details: { private: "refresh-private-sentinel" },
          },
        },
        { status },
      ),
    );
    const result = await requestApi({ ...options, method: "POST", json: {} }, wiring).catch(
      (error: unknown) => error,
    );
    expect(result).toMatchObject({
      status,
      code: codes[status],
      kind: status === 503 ? "unavailable" : "http",
    });
    expect(String(result).includes("private-sentinel")).toBe(false);
    expect(Object.hasOwn(result as object, "cause")).toBe(false);
    expect(fetch).toHaveBeenCalledTimes(1);
  },
);

test.each([
  [null, 1],
  ["bad-private-sentinel", 1],
  ["0", 1],
  ["31", 1],
  ["30", 30],
  ["2", 2],
])("bounded retry-after (case %#)", async (header, expected) => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "provisioning_unavailable", message: "safe", details: {} } },
      { status: 503, headers: header ? { "Retry-After": header } : {} },
    ),
  );
  await expect(requestApi(options, wiring)).rejects.toMatchObject({
    retryAfter: expected,
    code: "provisioning_unavailable",
  });
});

test.each([
  ["60", 60],
  ["3600", 3600],
  ["86400", 86400],
  ["86401", 1],
  ["bad", 1],
])("rate limits preserve bounded long Retry-After (%s)", async (header, expected) => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "rate_limited", message: "private server copy", details: {} } },
      { status: 429, headers: { "Retry-After": String(header) } },
    ),
  );
  await expect(requestApi(options, wiring)).rejects.toMatchObject({
    kind: "http",
    status: 429,
    code: "rate_limited",
    retryAfter: expected,
  });
  expect(fetch).toHaveBeenCalledTimes(1);
});

test.each(["malformed", "invalid_success", "invalid_error", "network", "redirect"])(
  "contract/network failures discard raw values (case %#)",
  async (scenario) => {
    if (scenario === "malformed")
      vi.mocked(fetch).mockResolvedValueOnce(new Response("private-sentinel"));
    if (scenario === "invalid_success")
      vi.mocked(fetch).mockResolvedValueOnce(Response.json({ secret: "private-sentinel" }));
    if (scenario === "invalid_error")
      vi.mocked(fetch).mockResolvedValueOnce(
        Response.json({ private: "private-sentinel" }, { status: 401 }),
      );
    if (scenario === "network")
      vi.mocked(fetch).mockRejectedValueOnce(new Error("access-private-sentinel"));
    if (scenario === "redirect")
      vi.mocked(fetch).mockResolvedValueOnce({ redirected: true, ok: true } as Response);
    const error = await requestApi(options, wiring).catch((value: unknown) => value);
    expect(error instanceof ApiFailure).toBe(true);
    expect(String(error).includes("private-sentinel")).toBe(false);
    expect(Object.hasOwn(error as object, "cause")).toBe(false);
  },
);

test("revision changes during final reconciliation make success and 401 inert", async () => {
  for (const status of [200, 401]) {
    revision = 1;
    vi.mocked(fetch).mockResolvedValueOnce(
      Response.json(
        status === 200
          ? { ok: true }
          : { error: { code: "invalid_token", message: "safe", details: {} } },
        { status },
      ),
    );
    readCredential.mockResolvedValueOnce(credential).mockImplementationOnce(async () => {
      revision = 2;
      return { ...credential, revision };
    });
    await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "cancelled" });
  }
});

test("API cancellation removes caller listeners without logging exception values", async () => {
  const controller = new AbortController();
  const remove = vi.spyOn(controller.signal, "removeEventListener");
  const pending = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(pending.promise);
  const result = requestApi({ ...options, signal: controller.signal }, wiring).catch(
    (error: unknown) => error,
  );
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  controller.abort(new Error("access-private-sentinel"));
  const failure = await result;
  expect(failure).toMatchObject({ kind: "cancelled" });
  expect(String(failure).includes("private-sentinel")).toBe(false);
  expect(remove).toHaveBeenCalledWith("abort", expect.any(Function));
  pending.resolve(Response.json({ ok: true }));
});

test.each([
  [403, "insufficient_ledger_role"],
  [409, "transaction_voided"],
  [409, "transaction_state_conflict"],
  [409, "allocation_state_conflict"],
  [413, "request_body_too_large"],
  [415, "unsupported_media_type"],
  [422, "validation_error"],
  [422, "allocation_total_mismatch"],
  [422, "allocation_category_ineligible"],
  [422, "payment_method_ineligible"],
  [503, "category_unavailable"],
  [503, "payment_method_unavailable"],
  [503, "authorization_unavailable"],
  [503, "transaction_unavailable"],
  [409, "evidence_bundle_not_reorderable"],
] as const)("resource error classification stays fixed (case %#)", async (status, code) => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code, message: "private-sentinel", details: { unsafe: "private-sentinel" } } },
      { status },
    ),
  );
  const result = await requestApi(options, wiring).catch((error: unknown) => error);
  expect(result instanceof ApiFailure && result.code === code && result.status === status).toBe(
    true,
  );
  expect(String(result).includes("private-sentinel")).toBe(false);
});

test("multipart keeps the browser boundary, current credential and fixed 8-minute deadline without replay", async () => {
  vi.useFakeTimers();
  const multipart = new FormData();
  multipart.append("files", new File(["synthetic"], "receipt.png", { type: "image/png" }));
  const delayed = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(delayed.promise);
  let settled = false;
  const pending = requestApi(
    { ...options, method: "POST", multipart, cache: "no-store" },
    wiring,
  ).catch((error: unknown) => {
    settled = true;
    return error;
  });
  await vi.advanceTimersByTimeAsync(20_000);
  expect(settled).toBe(false);
  const init = vi.mocked(fetch).mock.calls[0][1]!;
  expect(init.body).toBe(multipart);
  expect(new Headers(init.headers).get("Content-Type")).toBeNull();
  expect(init.cache).toBe("no-store");
  await vi.advanceTimersByTimeAsync(8 * 60_000 - 20_000);
  expect(await pending).toMatchObject({ kind: "unavailable" });
  expect(fetch).toHaveBeenCalledTimes(1);
  delayed.resolve(Response.json({ ok: true }));
  await vi.advanceTimersByTimeAsync(0);
  expect(vi.getTimerCount()).toBe(0);
});

test("multipart and JSON cannot be mixed", async () => {
  await expect(
    requestApi({ ...options, method: "POST", json: {}, multipart: new FormData() }, wiring),
  ).rejects.toMatchObject({ kind: "contract" });
  expect(fetch).not.toHaveBeenCalled();
});

test("synchronous text proposal deadline allows interpretation but stays bounded without replay", async () => {
  vi.useFakeTimers();
  const delayed = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(delayed.promise);
  let settled = false;
  const pending = requestApi(
    {
      ...options,
      path: "/api/v1/ledgers/00000000-0000-4000-8000-000000000002/proposals",
      method: "POST",
      json: { text: "synthetic description" },
    },
    wiring,
  ).catch((error: unknown) => {
    settled = true;
    return error;
  });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(settled).toBe(false);
  await vi.advanceTimersByTimeAsync(10_000);
  expect(await pending).toMatchObject({ kind: "unavailable" });
  expect(fetch).toHaveBeenCalledOnce();
  delayed.resolve(Response.json({ ok: true }));
  await vi.advanceTimersByTimeAsync(0);
  expect(vi.getTimerCount()).toBe(0);
});

const jpegSignature = new Uint8Array([255, 216, 255, 224, 0, 16, 74, 70]);
const imageOptions = {
  path: "/api/v1/ledgers/synthetic/evidence/files/synthetic/download?variant=archival",
  schema: z.custom<Blob>((value) => value instanceof Blob),
  responseType: "image" as const,
  cache: "no-store" as const,
};
test("authenticated bounded image bytes use the same credential reconciliation and no-store policy", async () => {
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response(jpegSignature, {
      headers: { "Content-Type": "image/jpeg", "Content-Length": "8" },
    }),
  );
  const blob = await requestApi(imageOptions, wiring);
  expect(blob.size).toBe(8);
  expect(blob.type).toBe("image/jpeg");
  const init = vi.mocked(fetch).mock.calls[0][1]!;
  expect(new Headers(init.headers).get("Accept")).toBe("image/jpeg, image/webp");
  expect(init).toMatchObject({
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
    referrerPolicy: "no-referrer",
  });
  readCredential.mockResolvedValueOnce(credential).mockImplementationOnce(async () => {
    revision = 2;
    return { ...credential, revision };
  });
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response(jpegSignature, { headers: { "Content-Type": "image/jpeg" } }),
  );
  await expect(requestApi(imageOptions, wiring)).rejects.toMatchObject({ kind: "cancelled" });
});

test.each(["mime", "signature", "empty", "declared_size", "streamed_size", "length_mismatch"])(
  "image content rejects invalid %s before exposing a blob",
  async (scenario) => {
    const headers: Record<string, string> = {
      "Content-Type": scenario === "mime" ? "image/svg+xml" : "image/jpeg",
    };
    let body: Uint8Array<ArrayBuffer> = jpegSignature;
    if (scenario === "signature") body = new Uint8Array([60, 115, 118, 103, 62]);
    if (scenario === "empty") body = new Uint8Array();
    if (scenario === "declared_size") headers["Content-Length"] = String(20 * 1024 * 1024 + 1);
    if (scenario === "streamed_size") body = new Uint8Array(20 * 1024 * 1024 + 1);
    if (scenario === "length_mismatch") headers["Content-Length"] = "9";
    vi.mocked(fetch).mockResolvedValueOnce(new Response(body, { headers }));
    await expect(requestApi(imageOptions, wiring)).rejects.toMatchObject({ kind: "contract" });
  },
);

test("cancelled image reads cannot deliver bytes and binary errors keep only allowlisted codes", async () => {
  const stream = new TransformStream<Uint8Array, Uint8Array>();
  const writer = stream.writable.getWriter();
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response(stream.readable, { headers: { "Content-Type": "image/jpeg" } }),
  );
  const controller = new AbortController();
  const pending = requestApi({ ...imageOptions, signal: controller.signal }, wiring).catch(
    (error: unknown) => error,
  );
  await writer.write(jpegSignature);
  controller.abort();
  expect(await pending).toMatchObject({ kind: "cancelled" });
  await writer.close();
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "evidence_unavailable", message: "private storage key", details: {} } },
      { status: 503 },
    ),
  );
  const failure = await requestApi(imageOptions, wiring).catch((error: unknown) => error);
  expect(failure).toMatchObject({ kind: "unavailable", code: "evidence_unavailable" });
  expect(String(failure)).not.toContain("private");
});

test.each(["DELETE", "POST"] as const)(
  "empty %s 204 is schema checked without trying to parse JSON",
  async (method) => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(
      requestApi({ ...options, method, schema: z.undefined() }, wiring),
    ).resolves.toBeUndefined();
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(requestApi({ ...options, method }, wiring)).rejects.toMatchObject({
      kind: "contract",
    });
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(requestApi(options, wiring)).rejects.toMatchObject({ kind: "contract" });
  },
);

const exportOptions = {
  ...imageOptions,
  path: "/api/v1/ledgers/synthetic/exports/transactions?format=csv",
  responseType: "csv" as const,
};
const exportHeaders = {
  "Content-Type": "text/csv; charset=utf-8",
  "Content-Disposition": "attachment; filename=transactions.csv",
  "Cache-Control": "no-store",
};
test("export bytes retain credential reconciliation, no-store fetch and a bounded Blob", async () => {
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response("amount\r\n1.0001", { headers: exportHeaders }),
  );
  const blob = await requestApi(exportOptions, wiring);
  expect(blob.type).toBe("text/csv");
  expect(blob.size).toBe(14);
  expect(vi.mocked(fetch).mock.calls[0][1]).toMatchObject({
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
  });
  expect(new Headers(vi.mocked(fetch).mock.calls[0][1]!.headers).get("Accept")).toBe("text/csv");
  vi.mocked(fetch).mockResolvedValueOnce(
    new Response("[]", { headers: { ...exportHeaders, "Content-Type": "application/json" } }),
  );
  await expect(
    requestApi({ ...exportOptions, responseType: "json" }, wiring),
  ).resolves.toBeInstanceOf(Blob);
  readCredential.mockResolvedValueOnce(credential).mockImplementationOnce(async () => {
    revision = 2;
    return { ...credential, revision };
  });
  vi.mocked(fetch).mockResolvedValueOnce(new Response("private", { headers: exportHeaders }));
  await expect(requestApi(exportOptions, wiring)).rejects.toMatchObject({ kind: "cancelled" });
});

test.each(["mime", "cache", "attachment", "declared_size", "streamed_size"])(
  "export rejects %s before exposing its private bytes",
  async (invalid) => {
    const headers: Record<string, string> = { ...exportHeaders };
    if (invalid === "mime") headers["Content-Type"] = "text/html";
    if (invalid === "cache") delete headers["Cache-Control"];
    if (invalid === "attachment") headers["Content-Disposition"] = "inline";
    if (invalid === "declared_size") headers["Content-Length"] = String(32 * 1024 * 1024 + 1);
    vi.mocked(fetch).mockResolvedValueOnce(
      new Response(
        invalid === "streamed_size" ? new Uint8Array(32 * 1024 * 1024 + 1) : "synthetic",
        { headers },
      ),
    );
    await expect(requestApi(exportOptions, wiring)).rejects.toMatchObject({ kind: "contract" });
  },
);
test.each([
  [409, "reimbursement_conflict"],
  [409, "transaction_relations_conflict"],
  [422, "invalid_reimbursement"],
  [422, "reimbursement_limit_exceeded"],
] as const)("transport preserves safe reimbursement code %s %s", async (status, code) => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json({ error: { code, message: "private", details: {} } }, { status }),
  );
  await expect(requestApi(options, wiring)).rejects.toMatchObject({ status, code });
});
