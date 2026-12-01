import { z } from "zod";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createSessionCoordinator } from "../../lib/auth/session";
import { ProviderFailure, type ProviderObservation } from "../../lib/auth/provider";

const provider = vi.hoisted(() => ({
  readCredential: vi.fn(),
  readSecurity: vi.fn().mockResolvedValue({ required: false, factors: [] }),
  verifyFactor: vi.fn(),
  removeFactor: vi.fn(),
  reauthenticate: vi.fn(),
  signIn: vi.fn(),
  startOAuth: vi.fn(),
  exchangeCode: vi.fn(),
  refresh: vi.fn(),
  signOut: vi.fn(),
  dispose: vi.fn(),
  listeners: new Set<(value: ProviderObservation) => void>(),
}));
vi.mock("../../lib/auth/provider", async (load) => ({
  ...(await load<typeof import("../../lib/auth/provider")>()),
  createProviderSession: () => ({
    ...provider,
    subscribe: (listener: (value: ProviderObservation) => void) => {
      provider.listeners.add(listener);
      return () => provider.listeners.delete(listener);
    },
  }),
}));
function gate<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
const me = (suffix = "1") => ({
  user: { id: `00000000-0000-4000-8000-00000000000${suffix}`, email: null, display_name: null },
  ledgers: [
    {
      id: `00000000-0000-4000-8000-00000000001${suffix}`,
      name: "Personal",
      role: "owner",
      base_currency: "USD",
      timezone: "UTC",
    },
  ],
});
let credential: {
  accessToken: string;
  principal: string;
  revision: number;
  expiresAt: number;
} | null;
const coordinators: ReturnType<typeof createSessionCoordinator>[] = [];
const barrierKey = "greenapple:logout:https://synthetic.supabase.co";
// Node 25 exposes a different global localStorage; exercise the browser realm.
const localStorage = (globalThis as unknown as { jsdom: { window: Window } }).jsdom.window
  .localStorage;
function coordinator() {
  const value = createSessionCoordinator();
  coordinators.push(value);
  value.start();
  return value;
}
function observe(event: ProviderObservation["event"], principal = "A", usable = true) {
  if (event === "SIGNED_OUT") credential = null;
  else if (credential)
    credential = {
      ...credential,
      principal,
      revision:
        event === "TOKEN_REFRESHED" || principal !== credential.principal
          ? credential.revision + 1
          : credential.revision,
      accessToken:
        event === "TOKEN_REFRESHED" ? "rotated-private-sentinel" : credential.accessToken,
    };
  for (const listener of provider.listeners)
    listener({
      event,
      principal: credential?.principal ?? null,
      revision: credential?.revision ?? 0,
      usable,
    });
}
const authenticated = (value: ReturnType<typeof coordinator>) =>
  vi.waitFor(() => expect(value.getSnapshot().tag).toBe("authenticated"));
beforeEach(() => {
  vi.stubGlobal("localStorage", localStorage);
  localStorage.clear();
  provider.listeners.clear();
  provider.readSecurity.mockResolvedValue({ required: false, factors: [] });
  credential = {
    accessToken: "access-private-sentinel",
    principal: "A",
    revision: 1,
    expiresAt: Date.now() + 3600_000,
  };
  provider.readCredential.mockImplementation(async () => credential);
  provider.signIn.mockImplementation(async () => credential);
  provider.startOAuth.mockResolvedValue(undefined);
  provider.exchangeCode.mockImplementation(async () => credential);
  provider.refresh.mockImplementation(async () => {
    observe("TOKEN_REFRESHED");
    return credential;
  });
  provider.verifyFactor.mockResolvedValue(undefined);
  provider.removeFactor.mockResolvedValue(undefined);
  provider.signOut.mockResolvedValue(undefined);
  provider.dispose.mockResolvedValue(undefined);
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockImplementation(async (path: string) =>
        path === "/api/v1/me/mfa" ? new Response(null, { status: 204 }) : Response.json(me()),
      ),
  );
});
afterEach(() => {
  for (const value of coordinators.splice(0)) value.dispose();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

test("unreachable IdP on login grants no ledger or API access", async () => {
  credential = null;
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  provider.signIn.mockRejectedValueOnce(new ProviderFailure("unavailable"));
  await value.signIn("synthetic@example.invalid", "synthetic-password");
  expect(value.getSnapshot()).toMatchObject({ tag: "temporarily_unavailable", reason: "provider" });
  expect("me" in value.getSnapshot()).toBe(false);
  await expect(value.request({ path: "/api/v1/me", schema: z.unknown() })).rejects.toThrow();
  expect(fetch).not.toHaveBeenCalled();
});

test("refresh_keeps_authenticated_me_and_shell", async () => {
  const value = coordinator();
  await authenticated(value);
  const original = value.getSnapshot();
  const tags: string[] = [];
  value.subscribe(() => tags.push(value.getSnapshot().tag));
  observe("TOKEN_REFRESHED");
  observe("SIGNED_IN");
  await provider.readCredential();
  expect(value.getSnapshot()).toBe(original);
  expect(tags).not.toContain("bootstrapping");
  expect(fetch).toHaveBeenCalledTimes(1);
});

test.each(["bootstrap", "data"] as const)(
  "not_invited from %s blocks requests through refresh and restoration",
  async (source) => {
    const denial = () =>
      Response.json(
        {
          error: {
            code: "not_invited",
            message: "backend-private-sentinel",
            details: {},
          },
        },
        { status: 403 },
      );
    if (source === "bootstrap") vi.mocked(fetch).mockResolvedValueOnce(denial());
    const value = coordinator();
    if (source === "data") {
      await authenticated(value);
      vi.mocked(fetch).mockResolvedValueOnce(denial());
      await expect(
        value.request({ path: "/api/v1/later", schema: z.unknown() }),
      ).rejects.toMatchObject({ code: "not_invited" });
    }
    await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("not_invited"));
    expect("me" in value.getSnapshot()).toBe(false);
    const calls = vi.mocked(fetch).mock.calls.length;
    value.retry();
    observe("TOKEN_REFRESHED");
    await provider.readCredential();
    window.dispatchEvent(new PageTransitionEvent("pagehide"));
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    await provider.readCredential();
    expect(value.getSnapshot().tag).toBe("not_invited");
    await expect(
      value.request({ path: "/api/v1/later", schema: z.unknown() }),
    ).rejects.toMatchObject({ kind: "unauthenticated" });
    expect(fetch).toHaveBeenCalledTimes(calls);
    expect(provider.refresh).not.toHaveBeenCalled();
    await value.signOut();
    expect(value.getSnapshot().tag).toBe("unauthenticated");
    expect(provider.signOut).toHaveBeenCalledTimes(1);
  },
);

test("refresh_supersedes_initial_bootstrap", async () => {
  const old = gate<Response>();
  const fresh = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise).mockReturnValueOnce(fresh.promise);
  const value = coordinator();
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  observe("TOKEN_REFRESHED");
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  old.resolve(Response.json(me("2")));
  fresh.resolve(Response.json(me()));
  await authenticated(value);
  const state = value.getSnapshot();
  expect(state.tag === "authenticated" && state.me.user.id === me().user.id).toBe(true);
});

test.each([200, 401])("old_revision_api_success_and_401_are_inert (%i)", async (status) => {
  const value = coordinator();
  await authenticated(value);
  const before = value.getSnapshot();
  const old = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise);
  const outcome = value
    .request({ path: "/api/v1/later", schema: z.strictObject({ ok: z.boolean() }) })
    .catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  observe("TOKEN_REFRESHED");
  old.resolve(
    Response.json(
      status === 200
        ? { ok: true }
        : { error: { code: "invalid_token", message: "private-sentinel", details: {} } },
      { status },
    ),
  );
  expect(await outcome).toMatchObject({ kind: "cancelled" });
  expect(value.getSnapshot()).toBe(before);
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ ok: true }));
  await value.request({ path: "/api/v1/later", schema: z.strictObject({ ok: z.boolean() }) });
  const init = vi.mocked(fetch).mock.calls.at(-1)![1]!;
  expect(
    (init.headers as Record<string, string>).Authorization === `Bearer ${credential!.accessToken}`,
  ).toBe(true);
  expect(provider.refresh).not.toHaveBeenCalled();
});

test.each(["success", "failure", "json"])(
  "logout_and_account_replacement_reject_late_me (%s)",
  async (phase) => {
    const old = gate<Response>();
    const json = gate<unknown>();
    vi.mocked(fetch).mockReturnValueOnce(old.promise);
    const value = coordinator();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    if (phase === "json")
      old.resolve({
        ok: true,
        redirected: false,
        status: 200,
        json: () => json.promise,
      } as Response);
    observe("SIGNED_IN", "B");
    await authenticated(value);
    const replacement = value.getSnapshot();
    if (phase === "failure") old.reject(new Error("access-private-sentinel"));
    else if (phase === "json") json.resolve(me("2"));
    else old.resolve(Response.json(me("2")));
    await value.signOut();
    expect(value.getSnapshot().tag).toBe("unauthenticated");
    expect(replacement.tag).toBe("authenticated");
  },
);

test("same_principal_explicit_login_changes_generation", async () => {
  const value = coordinator();
  await authenticated(value);
  const before = value.getSnapshot();
  const old = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise);
  const result = value
    .request({ path: "/api/v1/later", schema: z.strictObject({ ok: z.boolean() }) })
    .catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  await authenticated(value);
  old.resolve(Response.json({ ok: true }));
  expect(await result).toMatchObject({ kind: "cancelled" });
  expect(value.getSnapshot()).not.toBe(before);
  expect(fetch).toHaveBeenCalledTimes(3);
});

test.each(["logout", "replacement"])(
  "logout_and_account_replacement_reject_late_me (queued publication %s)",
  async (intent) => {
    const old = gate<Response>();
    const fresh = gate<Response>();
    vi.mocked(fetch).mockReturnValueOnce(old.promise).mockReturnValueOnce(fresh.promise);
    const value = coordinator();
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    const publications: VoidFunction[] = [];
    const queue = vi.spyOn(globalThis, "queueMicrotask").mockImplementation((callback) => {
      publications.push(callback);
    });
    // A plain fetch response avoids intercepting WHATWG stream microtasks from
    // Response.json itself. Hold the coordinator's actual publication callback,
    // after response parsing and the final credential read have completed.
    old.resolve({
      ok: true,
      status: 200,
      redirected: false,
      json: async () => me("2"),
    } as Response);
    await vi.waitFor(() => expect(publications).toHaveLength(1));
    expect(provider.readCredential).toHaveBeenCalledTimes(3);
    queue.mockRestore();
    if (intent === "logout") await value.signOut();
    else {
      observe("SIGNED_IN", "B");
      await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    }
    publications[0]();
    expect(value.getSnapshot().tag).toBe(intent === "logout" ? "unauthenticated" : "bootstrapping");
    expect("me" in value.getSnapshot()).toBe(false);
    fresh.resolve(Response.json(me()));
    if (intent === "replacement") await authenticated(value);
  },
);

test("initial_read_cannot_reverse_signout", async () => {
  const old = gate<typeof credential>();
  provider.readCredential.mockReturnValueOnce(old.promise);
  const value = coordinator();
  const initial = credential;
  observe("SIGNED_OUT");
  old.resolve(initial);
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  expect(fetch).not.toHaveBeenCalled();
});

test("startup storage probing cannot overwrite a concurrent logout", async () => {
  const denial = JSON.stringify({ revision: "newer-denial", blocked: true });
  localStorage.setItem(barrierKey, JSON.stringify({ revision: "older", blocked: false }));
  const native = Storage.prototype.setItem;
  let competing = false;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
    if (!competing) {
      competing = true;
      native.call(localStorage, barrierKey, denial);
    }
    native.call(this, key, value);
  });
  const value = coordinator();
  expect(localStorage.getItem(barrierKey) === denial).toBe(true);
  expect(value.getSnapshot().tag).toBe("unauthenticated");
  expect("me" in value.getSnapshot()).toBe(false);
  expect(fetch).not.toHaveBeenCalled();
  value.dispose();
  expect(coordinator().getSnapshot().tag).toBe("unauthenticated");
});

test("login reopening cannot overwrite a logout between its check and write", async () => {
  const denial = JSON.stringify({ revision: "newer-denial", blocked: true });
  localStorage.setItem(barrierKey, JSON.stringify({ revision: "older", blocked: true }));
  const value = coordinator();
  const native = Storage.prototype.setItem;
  let competing = false;
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, data) {
    if (!competing && (key === barrierKey || key === `${barrierKey}:reopen`)) {
      competing = true;
      native.call(localStorage, barrierKey, denial);
    }
    native.call(this, key, data);
  });
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  expect(competing).toBe(true);
  expect(localStorage.getItem(barrierKey) === denial).toBe(true);
  expect(value.getSnapshot().tag).toBe("unauthenticated");
  expect("me" in value.getSnapshot()).toBe(false);
  expect(fetch).not.toHaveBeenCalled();
  value.dispose();
  expect(coordinator().getSnapshot().tag).toBe("unauthenticated");
});

test.each(["obsolete", "malformed", "extra-field"])(
  "reopening metadata cannot bypass denial (%s)",
  (kind) => {
    localStorage.setItem(barrierKey, JSON.stringify({ revision: "newer-denial", blocked: true }));
    localStorage.setItem(
      `${barrierKey}:reopen`,
      kind === "malformed"
        ? "invalid"
        : JSON.stringify(
            kind === "obsolete" ? { revision: "older" } : { revision: "newer-denial", extra: true },
          ),
    );
    const value = coordinator();
    expect(value.getSnapshot().tag).toBe(kind === "obsolete" ? "unauthenticated" : "auth_error");
    expect("me" in value.getSnapshot()).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
  },
);

test("disposed_lifetime_cannot_publish", async () => {
  const old = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise);
  const first = coordinator();
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  first.dispose();
  const second = coordinator();
  await authenticated(second);
  old.resolve(Response.json(me("2")));
  expect(first.getSnapshot().tag).not.toBe("authenticated");
  expect(second.getSnapshot().tag).toBe("authenticated");
});

test("duplicate_events_join_attempt", async () => {
  const old = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise);
  const value = coordinator();
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  observe("SIGNED_IN");
  observe("SIGNED_IN");
  old.resolve(Response.json(me()));
  await authenticated(value);
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("logout_denies_before_sdk_completion, rejection, reload and old sign-in", async () => {
  const value = coordinator();
  await authenticated(value);
  const pending = gate<void>();
  provider.signOut.mockReturnValueOnce(pending.promise);
  const logout = value.signOut();
  expect(value.getSnapshot().tag).toBe("unauthenticated");
  expect(JSON.parse(localStorage.getItem(barrierKey)!).blocked).toBe(true);
  const restored = coordinator();
  expect(restored.getSnapshot().tag).toBe("unauthenticated");
  pending.reject(new ProviderFailure("unavailable"));
  await logout;
  expect(value.getSnapshot()).toMatchObject({ tag: "unauthenticated", reason: "cleanup_failed" });
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  await authenticated(value);
  const login = gate<typeof credential>();
  provider.signIn.mockReturnValueOnce(login.promise);
  const old = value.signIn("synthetic@example.invalid", "password-private-sentinel");
  const out = value.signOut();
  login.resolve(credential);
  await old;
  await out;
  expect(value.getSnapshot().tag).toBe("unauthenticated");
  expect(JSON.parse(localStorage.getItem(barrierKey)!).blocked).toBe(true);
});

test.each(["success", "failure"])(
  "provider outage after logout keeps denial and safe feedback (%s)",
  async (cleanup) => {
    const value = coordinator();
    await authenticated(value);
    if (cleanup === "failure")
      provider.signOut.mockRejectedValueOnce(new ProviderFailure("unavailable"));
    await value.signOut();
    const barrier = localStorage.getItem(barrierKey);
    provider.signIn.mockRejectedValueOnce(new ProviderFailure("unavailable"));
    await value.signIn("synthetic@example.invalid", "password-private-sentinel");
    expect(value.getSnapshot()).toMatchObject({
      tag: "temporarily_unavailable",
      reason: "provider",
      pending: false,
    });
    expect("me" in value.getSnapshot()).toBe(false);
    expect(localStorage.getItem(barrierKey)).toBe(barrier);
    expect(fetch).toHaveBeenCalledTimes(1);
    observe("SIGNED_IN");
    expect(value.getSnapshot().tag).not.toBe("authenticated");
    await value.signIn("synthetic@example.invalid", "password-private-sentinel");
    await authenticated(value);
    // Reopening is effective only for this denial revision; restoration must
    // still obtain a fresh verified /me, not rely on a persisted false flag.
    await authenticated(coordinator());
  },
);

test("bootstrap_recovery_is_bounded", async () => {
  vi.mocked(fetch).mockImplementation(async () =>
    Response.json(
      { error: { code: "invalid_token", message: "safe", details: {} } },
      { status: 401 },
    ),
  );
  const value = coordinator();
  await vi.waitFor(() =>
    expect(value.getSnapshot()).toMatchObject({ tag: "auth_error", reason: "invalid_token" }),
  );
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(provider.refresh).toHaveBeenCalledTimes(1);
  observe("TOKEN_REFRESHED");
  observe("SIGNED_IN");
  expect(fetch).toHaveBeenCalledTimes(2);
});

test.each([409, 429, 503])("outage_and_conflict_do_not_loop (%i)", async (status) => {
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      {
        error: {
          code:
            status === 409
              ? "provisioning_state_conflict"
              : status === 429
                ? "rate_limited"
                : "provisioning_unavailable",
          message: "safe",
          details: {},
        },
      },
      { status },
    ),
  );
  const value = coordinator();
  await vi.waitFor(() =>
    expect(value.getSnapshot().tag).toBe(
      status === 409 ? "provisioning_conflict" : "temporarily_unavailable",
    ),
  );
  observe("TOKEN_REFRESHED");
  observe("SIGNED_IN");
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(provider.signOut).not.toHaveBeenCalled();
  observe("SIGNED_OUT");
  expect(value.getSnapshot().tag).toBe("unauthenticated");
});

test("usable credential survives proactive refresh failure; expired credential hides private shell", async () => {
  const value = coordinator();
  await authenticated(value);
  const before = value.getSnapshot();
  provider.readCredential.mockRejectedValueOnce(new ProviderFailure("unavailable"));
  observe("TOKEN_REFRESHED", "A", true);
  await vi.waitFor(() => expect(provider.readCredential.mock.calls.length).toBeGreaterThan(3));
  expect(value.getSnapshot()).toBe(before);
  observe("TOKEN_REFRESHED", "A", false);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  expect("me" in value.getSnapshot()).toBe(false);
  expect(provider.signOut).not.toHaveBeenCalled();
  observe("SIGNED_OUT");
  expect(value.getSnapshot().tag).toBe("unauthenticated");
});

test("superseded_retry_timer_is_inert", async () => {
  vi.useFakeTimers();
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "provisioning_unavailable", message: "safe", details: {} } },
      { status: 503, headers: { "Retry-After": "2" } },
    ),
  );
  const value = coordinator();
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  value.retry();
  expect(fetch).toHaveBeenCalledTimes(1);
  await value.signOut();
  await vi.advanceTimersByTimeAsync(3000);
  value.retry();
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("storage failure fails closed at startup and logout without false persistence claims", async () => {
  const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("private-sentinel");
  });
  const unsupported = coordinator();
  expect(unsupported.getSnapshot()).toMatchObject({ tag: "auth_error", reason: "storage" });
  set.mockRestore();
  const value = coordinator();
  await authenticated(value);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("private-sentinel");
  });
  await value.signOut();
  expect(value.getSnapshot()).toMatchObject({
    tag: "unauthenticated",
    reason: "storage_cleanup_failed",
  });
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  expect(value.getSnapshot().tag).toBe("unauthenticated");
});

test("credential expiry hides the shell during refresh outage without provider deletion", async () => {
  vi.useFakeTimers();
  credential!.expiresAt = Date.now() + 1000;
  const value = coordinator();
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("authenticated");
  provider.readCredential.mockRejectedValue(new ProviderFailure("unavailable"));
  await vi.advanceTimersByTimeAsync(1000);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  expect("me" in value.getSnapshot()).toBe(false);
  expect(provider.signOut).not.toHaveBeenCalled();
  observe("SIGNED_OUT");
  expect(value.getSnapshot().tag).toBe("unauthenticated");
});

test("indeterminate sign-in timeout stays gated and its late success cannot bootstrap", async () => {
  vi.useFakeTimers();
  credential = null;
  const value = coordinator();
  await vi.advanceTimersByTimeAsync(0);
  const pending = gate<typeof credential>();
  provider.signIn.mockReturnValueOnce(pending.promise);
  const login = value.signIn("synthetic@example.invalid", "password-private-sentinel");
  await vi.advanceTimersByTimeAsync(20_000);
  await login;
  expect(value.getSnapshot()).toMatchObject({ tag: "temporarily_unavailable", pending: true });
  value.retry();
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  expect(provider.signIn).toHaveBeenCalledTimes(1);
  pending.resolve(null);
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot()).toMatchObject({ tag: "temporarily_unavailable", pending: false });
  expect(fetch).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

test("pagehide hides private data synchronously and pageshow needs fresh me", async () => {
  const value = coordinator();
  await authenticated(value);
  const fresh = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(fresh.promise);
  window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
  expect("me" in value.getSnapshot()).toBe(false);
  window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(value.getSnapshot().tag).toBe("bootstrapping");
  fresh.resolve(Response.json(me()));
  await authenticated(value);
});

test("logout barrier is re-read before delivery even without a storage notification", async () => {
  const value = coordinator();
  await authenticated(value);
  const old = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(old.promise);
  const result = value
    .request({ path: "/api/v1/later", schema: z.strictObject({ ok: z.boolean() }) })
    .catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  localStorage.setItem(barrierKey, JSON.stringify({ revision: "new-denial", blocked: true }));
  old.resolve(Response.json({ ok: true }));
  expect(await result).toMatchObject({ kind: "cancelled" });
  expect(value.getSnapshot().tag).toBe("unauthenticated");
});

test("timed-out credential failure cannot overwrite a newer explicit retry", async () => {
  vi.useFakeTimers();
  const obsolete = gate<typeof credential>();
  const fresh = gate<Response>();
  provider.readCredential.mockResolvedValueOnce(credential).mockReturnValueOnce(obsolete.promise);
  vi.mocked(fetch).mockReturnValueOnce(fresh.promise);
  const value = coordinator();
  await vi.advanceTimersByTimeAsync(20_000);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  await vi.advanceTimersByTimeAsync(1000);
  value.retry();
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("bootstrapping");
  obsolete.reject(new ProviderFailure("unavailable"));
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("bootstrapping");
  fresh.resolve(Response.json(me()));
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("authenticated");
});

test("initial session acquisition has the same bounded deadline and ignores late success", async () => {
  vi.useFakeTimers();
  const old = gate<typeof credential>();
  provider.readCredential.mockReturnValueOnce(old.promise);
  const value = coordinator();
  await vi.advanceTimersByTimeAsync(20_000);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  old.resolve(credential);
  await vi.advanceTimersByTimeAsync(0);
  expect(value.getSnapshot().tag).toBe("temporarily_unavailable");
  expect(fetch).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

test("verified MFA gates restoration before any ledger bootstrap", async () => {
  provider.readSecurity.mockResolvedValue({
    required: true,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  });
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  expect(fetch).not.toHaveBeenCalled();
  await expect(
    value.request({ path: "/api/v1/later", schema: z.object({}) }),
  ).rejects.toMatchObject({ kind: "unauthenticated" });
  provider.verifyFactor.mockImplementationOnce(async () => {
    provider.readSecurity.mockResolvedValue({
      required: false,
      factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
    });
    observe("TOKEN_REFRESHED");
  });
  await value.verifyFactor("factor-id", "123456");
  await authenticated(value);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(vi.mocked(fetch).mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/me/mfa",
    "/api/v1/me",
  ]);
});

test("failed MFA verification keeps bootstrap closed and secrets out of presentation", async () => {
  provider.readSecurity.mockResolvedValue({
    required: true,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  });
  provider.verifyFactor.mockRejectedValueOnce(new ProviderFailure("invalid_code"));
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  await expect(value.verifyFactor("factor-id", "123456")).rejects.toMatchObject({
    kind: "invalid_code",
  });
  expect(fetch).not.toHaveBeenCalled();
  expect(JSON.stringify(value.getSnapshot()).includes("123456")).toBe(false);
});

test.each(["required", "unavailable"])(
  "a stale %s status read cannot invalidate a newer verification",
  async (outcome) => {
    const factors = [{ id: "factor-id", name: "Authenticator", verified: true }];
    provider.readSecurity.mockResolvedValue({ required: true, factors });
    const value = coordinator();
    await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
    const stale = gate<{ required: boolean; factors: typeof factors }>();
    provider.readSecurity.mockReturnValueOnce(stale.promise);
    provider.verifyFactor.mockRejectedValueOnce(new ProviderFailure("invalid_code"));
    await expect(value.verifyFactor("factor-id", "123456")).rejects.toMatchObject({
      kind: "invalid_code",
    });
    await vi.waitFor(() => expect(provider.readSecurity).toHaveBeenCalledTimes(2));
    const verification = gate<void>();
    provider.verifyFactor.mockImplementationOnce(async () => {
      await verification.promise;
      provider.readSecurity.mockResolvedValue({ required: false, factors });
      observe("MFA_CHALLENGE_VERIFIED");
    });
    const retry = value.verifyFactor("factor-id", "234567");
    const completed = expect(retry).resolves.toBeUndefined();
    await vi.waitFor(() => expect(provider.verifyFactor).toHaveBeenCalledTimes(2));
    if (outcome === "required") stale.resolve({ required: true, factors });
    else stale.reject(new ProviderFailure("unavailable"));
    await new Promise<void>((resolve) => queueMicrotask(() => queueMicrotask(resolve)));
    expect(fetch).not.toHaveBeenCalled();
    verification.resolve();
    await completed;
    await authenticated(value);
  },
);

test("a downgraded session clears private state before any further API dispatch", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.readSecurity.mockResolvedValue({
    required: true,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  });
  observe("TOKEN_REFRESHED");
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("reauthentication and fresh MFA events preserve the authenticated sheet until deletion", async () => {
  const value = coordinator();
  await authenticated(value);
  const tags: string[] = [];
  value.subscribe(() => tags.push(value.getSnapshot().tag));
  provider.reauthenticate.mockImplementationOnce(async () => {
    observe("SIGNED_IN");
    observe("TOKEN_REFRESHED");
    observe("MFA_CHALLENGE_VERIFIED");
  });
  await value.reauthenticate("synthetic-password", "factor-id", "123456");
  vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }));
  await value.request({
    path: "/api/v1/me",
    method: "DELETE",
    json: { confirmation: "DELETE MY DATA" },
    schema: z.undefined(),
  });
  expect(tags.every((tag) => tag === "authenticated")).toBe(true);
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(provider.reauthenticate).toHaveBeenCalledTimes(1);
});

test("reading factor status does not interrupt authenticated data reads", async () => {
  const value = coordinator();
  await authenticated(value);
  const pending = gate<{ required: boolean; factors: [] }>();
  provider.readSecurity.mockReturnValueOnce(pending.promise);
  const reading = value.readSecurity();
  await Promise.resolve();
  expect(value.getSnapshot().pending).toBe(false);
  vi.mocked(fetch).mockResolvedValueOnce(Response.json({ ok: true }));
  await expect(
    value.request({ path: "/api/v1/later", schema: z.object({ ok: z.boolean() }) }),
  ).resolves.toEqual({ ok: true });
  pending.resolve({ required: false, factors: [] });
  await reading;
});

test("server MFA denial without an enrolled factor never replays bootstrap with the denied credential", async () => {
  provider.readSecurity.mockResolvedValue({ required: false, factors: [] });
  vi.mocked(fetch).mockResolvedValue(
    Response.json(
      { error: { code: "mfa_required", message: "synthetic", details: {} } },
      { status: 401 },
    ),
  );
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  await vi.waitFor(() => expect(provider.readSecurity.mock.calls.length).toBeGreaterThanOrEqual(4));
  for (let index = 0; index < 10; index += 1) await Promise.resolve();
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(value.getSnapshot().tag).toBe("mfa_required");
  provider.readSecurity.mockResolvedValue({ required: false, factors: [] });
  vi.mocked(fetch).mockResolvedValue(Response.json(me()));
  observe("TOKEN_REFRESHED");
  await authenticated(value);
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("session loss without an SDK sign-out event clears a previous server MFA denial", async () => {
  vi.mocked(fetch).mockResolvedValue(
    Response.json(
      { error: { code: "mfa_required", message: "synthetic", details: {} } },
      { status: 401 },
    ),
  );
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  credential = null;
  window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  expect(fetch).toHaveBeenCalledTimes(1);
});

function verifiedStatus(verifiedCount = 1) {
  return {
    required: false,
    verifiedCount,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  };
}

test("verification persists MFA protection with the rotated credential before reporting success", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.verifyFactor.mockImplementationOnce(async () => {
    provider.readSecurity.mockResolvedValue(verifiedStatus());
    observe("TOKEN_REFRESHED");
  });
  await value.verifyFactor("factor-id", "123456");
  const [path, options] = vi.mocked(fetch).mock.calls.at(-1)!;
  expect(path).toBe("/api/v1/me/mfa");
  expect(options?.method).toBe("POST");
  expect(options?.body).toBe(JSON.stringify({ required: true }));
  expect(
    (options?.headers as Record<string, string>).Authorization ===
      `Bearer ${credential!.accessToken}`,
  ).toBe(true);
  expect(
    provider.verifyFactor.mock.invocationCallOrder[0] <
      vi.mocked(fetch).mock.invocationCallOrder.at(-1)!,
  ).toBe(true);
});

test("failed policy sync keeps sign-in challenge gated until an explicit successful retry", async () => {
  provider.readSecurity.mockResolvedValue({ ...verifiedStatus(), required: true });
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  provider.verifyFactor.mockImplementationOnce(async () => {
    provider.readSecurity.mockResolvedValue(verifiedStatus());
    observe("TOKEN_REFRESHED");
  });
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "internal_error", message: "synthetic", details: {} } },
      { status: 500 },
    ),
  );
  await expect(value.verifyFactor("factor-id", "123456")).rejects.toMatchObject({ kind: "sync" });
  for (let index = 0; index < 10; index += 1) await Promise.resolve();
  expect(value.getSnapshot().tag).toBe("mfa_required");
  expect(vi.mocked(fetch).mock.calls.every(([path]) => path === "/api/v1/me/mfa")).toBe(true);
  await value.verifyFactor("factor-id", "234567");
  await authenticated(value);
});

test.each([1, 2])(
  "factor removal updates the policy before provider removal (%i verified factors)",
  async (count) => {
    const value = coordinator();
    await authenticated(value);
    provider.readSecurity.mockResolvedValue(verifiedStatus(count));
    const order: string[] = [];
    provider.verifyFactor.mockImplementationOnce(async () => {
      order.push("verify");
      observe("TOKEN_REFRESHED");
    });
    vi.mocked(fetch).mockImplementationOnce(async (_path, options) => {
      order.push(`policy:${JSON.parse(String(options?.body)).required}`);
      return new Response(null, { status: 204 });
    });
    provider.removeFactor.mockImplementationOnce(async () => {
      order.push("remove");
    });
    await value.removeFactor("factor-id", "123456");
    expect(order).toEqual(["verify", `policy:${count > 1}`, "remove"]);
  },
);

test("provider removal failure restores required=true and rejects the operation", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  provider.removeFactor.mockRejectedValueOnce(new ProviderFailure("unavailable"));
  await expect(value.removeFactor("factor-id", "123456")).rejects.toMatchObject({
    kind: "removal",
  });
  const writes = vi.mocked(fetch).mock.calls.filter(([path]) => path === "/api/v1/me/mfa");
  expect(writes.map(([, options]) => JSON.parse(String(options?.body)).required)).toEqual([
    false,
    true,
  ]);
  expect(
    vi.mocked(fetch).mock.invocationCallOrder.at(-1)! >
      provider.removeFactor.mock.invocationCallOrder[0],
  ).toBe(true);
});

test("a policy-clear error prevents provider removal and restores protection", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  vi.mocked(fetch).mockResolvedValueOnce(
    Response.json(
      { error: { code: "internal_error", message: "synthetic", details: {} } },
      { status: 500 },
    ),
  );
  await expect(value.removeFactor("factor-id", "123456")).rejects.toMatchObject({
    kind: "removal",
  });
  expect(provider.removeFactor).not.toHaveBeenCalled();
  expect(JSON.parse(String(vi.mocked(fetch).mock.calls.at(-1)![1]?.body)).required).toBe(true);
});

test("failed policy restoration is reported distinctly instead of removal success", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  provider.removeFactor.mockRejectedValueOnce(new ProviderFailure("unavailable"));
  vi.mocked(fetch)
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "internal_error", message: "synthetic", details: {} } },
        { status: 500 },
      ),
    );
  await expect(value.removeFactor("factor-id", "123456")).rejects.toMatchObject({
    kind: "restore",
  });
});

test("rotation during policy clearing restores true with the latest credential and does not remove", async () => {
  const value = coordinator();
  await authenticated(value);
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  const waiting = gate<Response>();
  vi.mocked(fetch).mockReturnValueOnce(waiting.promise);
  const removal = value.removeFactor("factor-id", "123456").catch((error: unknown) => error);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  observe("TOKEN_REFRESHED");
  expect(await removal).toMatchObject({ kind: "removal" });
  expect(provider.removeFactor).not.toHaveBeenCalled();
  const options = vi.mocked(fetch).mock.calls.at(-1)![1]!;
  expect(JSON.parse(String(options.body)).required).toBe(true);
  expect(
    (options.headers as Record<string, string>).Authorization ===
      `Bearer ${credential!.accessToken}`,
  ).toBe(true);
  waiting.resolve(new Response(null, { status: 204 }));
});

test("a first-time enrolled user is provisioned privately after AAL2, then policy sync unlocks bootstrap", async () => {
  provider.readSecurity.mockResolvedValue({ ...verifiedStatus(), required: true });
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  provider.verifyFactor.mockImplementationOnce(async () => {
    provider.readSecurity.mockResolvedValue(verifiedStatus());
    observe("TOKEN_REFRESHED");
  });
  const policy = gate<Response>();
  vi.mocked(fetch)
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "not_found", message: "synthetic", details: {} } },
        { status: 404 },
      ),
    )
    .mockResolvedValueOnce(Response.json(me()))
    .mockReturnValueOnce(policy.promise);
  const verifying = value.verifyFactor("factor-id", "123456");
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
  expect(value.getSnapshot().tag).toBe("mfa_required");
  expect(vi.mocked(fetch).mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/me/mfa",
    "/api/v1/me",
    "/api/v1/me/mfa",
  ]);
  policy.resolve(new Response(null, { status: 204 }));
  await verifying;
  await authenticated(value);
});

test("tombstoned first-time provisioning stops policy retries and keeps private state closed", async () => {
  provider.readSecurity.mockResolvedValue({ ...verifiedStatus(), required: true });
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  provider.verifyFactor.mockImplementationOnce(async () => {
    provider.readSecurity.mockResolvedValue(verifiedStatus());
    observe("TOKEN_REFRESHED");
  });
  vi.mocked(fetch)
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "not_found", message: "synthetic", details: {} } },
        { status: 404 },
      ),
    )
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "account_deleted", message: "synthetic", details: {} } },
        { status: 403 },
      ),
    );
  await expect(value.verifyFactor("factor-id", "123456")).rejects.toMatchObject({ kind: "sync" });
  expect(value.getSnapshot()).toMatchObject({ tag: "auth_error", reason: "account_deleted" });
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("restored AAL2 with existing factors provisions locally and persists policy before private publication", async () => {
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  const policy = gate<Response>();
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(me())).mockReturnValueOnce(policy.promise);
  const value = coordinator();
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(value.getSnapshot().tag).toBe("bootstrapping");
  expect(vi.mocked(fetch).mock.calls.map(([path]) => path)).toEqual([
    "/api/v1/me",
    "/api/v1/me/mfa",
  ]);
  expect(provider.verifyFactor).not.toHaveBeenCalled();
  policy.resolve(new Response(null, { status: 204 }));
  await authenticated(value);
});

test("failed policy sync on restored AAL2 never publishes private bootstrap data", async () => {
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  vi.mocked(fetch)
    .mockResolvedValueOnce(Response.json(me()))
    .mockResolvedValueOnce(
      Response.json(
        { error: { code: "internal_error", message: "synthetic", details: {} } },
        { status: 500 },
      ),
    );
  const value = coordinator();
  const tags: string[] = [];
  value.subscribe(() => tags.push(value.getSnapshot().tag));
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("temporarily_unavailable"));
  expect(tags).not.toContain("authenticated");
  expect(fetch).toHaveBeenCalledTimes(2);
});

test("sign-out during restored AAL2 policy synchronization rejects the late private bootstrap", async () => {
  provider.readSecurity.mockResolvedValue(verifiedStatus());
  const policy = gate<Response>();
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(me())).mockReturnValueOnce(policy.promise);
  const value = coordinator();
  const tags: string[] = [];
  value.subscribe(() => tags.push(value.getSnapshot().tag));
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  await value.signOut();
  policy.resolve(new Response(null, { status: 204 }));
  for (let index = 0; index < 10; index += 1) await Promise.resolve();
  expect(value.getSnapshot().tag).toBe("unauthenticated");
  expect(tags).not.toContain("authenticated");
});

test("Google sign-in leaves for the callback route and reports a failed start plainly", async () => {
  credential = null;
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  await value.startOAuth();
  expect(provider.startOAuth).toHaveBeenCalledWith(`${window.location.origin}/auth/callback`);
  expect(value.getSnapshot()).toMatchObject({ tag: "authenticating", pending: true });
  provider.startOAuth.mockRejectedValueOnce(new ProviderFailure("oauth_failed"));
  await value.startOAuth();
  expect(value.getSnapshot()).toMatchObject({ tag: "unauthenticated", reason: "oauth_failed" });
});

test("a Google code is exchanged like an explicit sign-in and reopens a prior logout", async () => {
  const value = coordinator();
  await authenticated(value);
  await value.signOut();
  expect(JSON.parse(localStorage.getItem(barrierKey)!).blocked).toBe(true);
  // A fresh page load on the callback route still sees the logout until the exchange succeeds.
  const callback = coordinator();
  expect(callback.getSnapshot().tag).toBe("unauthenticated");
  await callback.completeOAuth({ code: "synthetic-code" });
  expect(provider.exchangeCode).toHaveBeenCalledWith("synthetic-code");
  await authenticated(callback);
});

test("a Google sign-in with a verified factor stops at the authenticator step", async () => {
  credential = null;
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  credential = {
    accessToken: "google-private-sentinel",
    principal: "G",
    revision: 1,
    expiresAt: Date.now() + 3600_000,
  };
  provider.readSecurity.mockResolvedValue({
    required: true,
    factors: [{ id: "factor-id", name: "Authenticator", verified: true }],
  });
  await value.completeOAuth({ code: "synthetic-code" });
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("mfa_required"));
  expect(fetch).not.toHaveBeenCalled();
});

test.each([
  ["callback error", { failure: "oauth_not_invited" as const }, "oauth_not_invited"],
  ["callback failure", { failure: "oauth_failed" as const }, "oauth_failed"],
  ["rejected code", { code: "expired-code" }, "oauth_failed"],
])("a Google %s signs nobody in", async (_, callback, reason) => {
  credential = null;
  const value = coordinator();
  await vi.waitFor(() => expect(value.getSnapshot().tag).toBe("unauthenticated"));
  provider.exchangeCode.mockRejectedValueOnce(new ProviderFailure("oauth_failed"));
  await value.completeOAuth(callback);
  expect(value.getSnapshot()).toMatchObject({ tag: "unauthenticated", reason });
  expect(fetch).not.toHaveBeenCalled();
});
