import type { AuthChangeEvent, Session } from "@supabase/supabase-js";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { createProviderSession } from "../../lib/auth/provider";

const sdk = vi.hoisted(() => ({
  create: vi.fn(),
  listFactors: vi.fn(),
  getAuthenticatorAssuranceLevel: vi.fn(),
  enroll: vi.fn(),
  challenge: vi.fn(),
  verify: vi.fn(),
  unenroll: vi.fn(),
  getSession: vi.fn(),
  signInWithPassword: vi.fn(),
  signInWithOAuth: vi.fn(),
  exchangeCodeForSession: vi.fn(),
  refreshSession: vi.fn(),
  signOut: vi.fn(),
  unsubscribe: vi.fn(),
  dispose: vi.fn(),
  callback: null as null | ((event: AuthChangeEvent, session: Session | null) => void),
}));
vi.mock("@supabase/supabase-js", () => ({ createClient: sdk.create }));

const adapters: ReturnType<typeof createProviderSession>[] = [];
const session = (token = "access-private-sentinel", expires = Date.now() / 1000 + 3600) =>
  ({
    access_token: token,
    refresh_token: "refresh-private-sentinel",
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expires,
    user: { id: "provider-hint", email: "synthetic@example.invalid" },
  }) as Session;

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  sdk.create.mockReturnValue({
    auth: {
      mfa: {
        listFactors: sdk.listFactors,
        getAuthenticatorAssuranceLevel: sdk.getAuthenticatorAssuranceLevel,
        enroll: sdk.enroll,
        challenge: sdk.challenge,
        verify: sdk.verify,
        unenroll: sdk.unenroll,
      },
      getSession: sdk.getSession,
      signInWithPassword: sdk.signInWithPassword,
      signInWithOAuth: sdk.signInWithOAuth,
      exchangeCodeForSession: sdk.exchangeCodeForSession,
      refreshSession: sdk.refreshSession,
      signOut: sdk.signOut,
      dispose: sdk.dispose,
      onAuthStateChange: (callback: typeof sdk.callback) => {
        sdk.callback = callback;
        return { data: { subscription: { unsubscribe: sdk.unsubscribe } } };
      },
    },
  });
  sdk.listFactors.mockResolvedValue({ data: { all: [] }, error: null });
  sdk.getAuthenticatorAssuranceLevel.mockResolvedValue({
    data: { currentLevel: "aal1", nextLevel: "aal1" },
    error: null,
  });
  sdk.challenge.mockResolvedValue({ data: { id: "challenge-id" }, error: null });
  sdk.verify.mockResolvedValue({ data: {}, error: null });
  sdk.unenroll.mockResolvedValue({ data: {}, error: null });
  sdk.getSession.mockResolvedValue({ data: { session: session() }, error: null });
  sdk.signInWithPassword.mockResolvedValue({ data: { session: session() }, error: null });
  sdk.refreshSession.mockResolvedValue({
    data: { session: session("rotated-private-sentinel") },
    error: null,
  });
  sdk.signOut.mockResolvedValue({ error: null });
  sdk.signInWithOAuth.mockResolvedValue({ data: {}, error: null });
  sdk.exchangeCodeForSession.mockResolvedValue({ data: { session: session() }, error: null });
  sdk.dispose.mockResolvedValue(undefined);
});
afterEach(async () => {
  for (const adapter of adapters.splice(0)) await adapter.dispose();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
function adapter() {
  const value = createProviderSession();
  adapters.push(value);
  return value;
}

test("SDK owns persistence, refresh and URL detection; logout is local", async () => {
  const value = adapter();
  expect(sdk.create.mock.calls[0][2].auth).toMatchObject({
    persistSession: true,
    autoRefreshToken: true,
    detectSessionInUrl: false,
    flowType: "pkce",
  });
  await value.signIn("synthetic@example.invalid", "password-private-sentinel");
  await value.signOut();
  expect(sdk.signOut).toHaveBeenCalledWith({ scope: "local" });
});

test("one client per live runtime and disposal unsubscribes", async () => {
  const first = adapter();
  const second = adapter();
  expect(sdk.create).toHaveBeenCalledTimes(1);
  await first.dispose();
  expect(sdk.unsubscribe).toHaveBeenCalledTimes(1);
  expect(sdk.dispose).not.toHaveBeenCalled();
  await second.dispose();
  expect(sdk.dispose).toHaveBeenCalledTimes(1);
});

test("observations are synchronous and credential-free; revisions reconcile", async () => {
  const value = adapter();
  const observed = vi.fn();
  value.subscribe(observed);
  const initial = await value.readCredential();
  const beforeCalls = sdk.getSession.mock.calls.length;
  sdk.callback!("SIGNED_IN", session());
  expect(sdk.getSession).toHaveBeenCalledTimes(beforeCalls);
  expect(JSON.stringify(observed.mock.calls).includes("private-sentinel")).toBe(false);
  expect(observed.mock.calls[0][0].revision).toBe(initial!.revision);
  sdk.callback!("TOKEN_REFRESHED", session("rotated-private-sentinel"));
  expect(observed.mock.calls[1][0].revision).toBe(initial!.revision + 1);
});

test("late credential read and INITIAL_SESSION cannot reverse a newer signout", async () => {
  const value = adapter();
  let resolve!: (result: unknown) => void;
  sdk.getSession.mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const read = value.readCredential();
  sdk.callback!("SIGNED_OUT", null);
  resolve({ data: { session: session() }, error: null });
  expect(await read).toBeNull();
  const observed = vi.fn();
  value.subscribe(observed);
  sdk.callback!("INITIAL_SESSION", session());
  expect(observed).not.toHaveBeenCalled();
});

test.each(["readCredential", "signIn", "refresh", "signOut"] as const)(
  "sanitizes %s errors including cause",
  async (operation) => {
    const value = adapter();
    const unsafe = new Error(
      "access-private-sentinel refresh-private-sentinel password-private-sentinel",
    );
    ({
      readCredential: sdk.getSession,
      signIn: sdk.signInWithPassword,
      refresh: sdk.refreshSession,
      signOut: sdk.signOut,
    })[operation].mockRejectedValueOnce(unsafe);
    const failure = await value[operation](
      "synthetic@example.invalid",
      "password-private-sentinel",
    ).catch((error: unknown) => error);
    expect(failure instanceof Error).toBe(true);
    expect(String(failure).includes("private-sentinel")).toBe(false);
    expect(Object.hasOwn(failure as object, "cause")).toBe(false);
  },
);

test("SDK expiry observations reject unusable access credentials", async () => {
  const value = adapter();
  sdk.getSession.mockResolvedValueOnce({
    data: { session: session("access-private-sentinel", Date.now() / 1000 - 1) },
    error: null,
  });
  await expect(value.readCredential()).rejects.toMatchObject({ kind: "unavailable" });
});

test("provider HTTP errors are scrubbed before the SDK can log them", async () => {
  adapter();
  const sdkFetch: typeof fetch = sdk.create.mock.calls[0][2].global.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          code: "invalid_credentials",
          message: "password-private-sentinel",
          error_description: "access-private-sentinel",
        }),
        { status: 400 },
      ),
    ),
  );
  const response = await sdkFetch("https://synthetic.supabase.co/auth/v1/token");
  expect(response.status).toBe(400);
  const body = await response.json();
  expect(body.code).toBe("invalid_credentials");
  // Pinned SDK reads legacy error_code when no version header is present.
  expect(body.error_code).toBe("invalid_credentials");
  expect(JSON.stringify(body).includes("private-sentinel")).toBe(false);
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("refresh-private-sentinel")));
  const error = await sdkFetch("https://synthetic.supabase.co/auth/v1/token").catch(
    (value: unknown) => value,
  );
  expect(String(error)).toBe("Error: provider_transport_unavailable");
  expect(Object.hasOwn(error as object, "cause")).toBe(false);
});

test("malformed successful provider JSON cannot reach SDK error logging", async () => {
  adapter();
  const sdkFetch: typeof fetch = sdk.create.mock.calls[0][2].global.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response("password-private-sentinel", { status: 200 })),
  );
  const response = await sdkFetch("https://synthetic.supabase.co/auth/v1/token");
  expect(response.status).toBe(502);
  expect((await response.text()).includes("private-sentinel")).toBe(false);
});

test("invalid credentials and definite missing sessions are distinct from provider outage", async () => {
  const value = adapter();
  sdk.signInWithPassword.mockResolvedValueOnce({
    data: { session: null },
    error: { code: "invalid_credentials", message: "password-private-sentinel" },
  });
  await expect(
    value.signIn("synthetic@example.invalid", "password-private-sentinel"),
  ).rejects.toMatchObject({ kind: "invalid_credentials" });
  sdk.refreshSession.mockResolvedValueOnce({
    data: { session: null },
    error: { name: "AuthSessionMissingError", message: "access-private-sentinel" },
  });
  await expect(value.refresh()).rejects.toMatchObject({ kind: "session_lost" });
});

test("failed proactive refresh preserves a still-usable credential, never an expired one", async () => {
  const value = adapter();
  const initial = await value.readCredential();
  sdk.refreshSession.mockResolvedValue({
    data: { session: null },
    error: { status: 503, message: "private-sentinel" },
  });
  expect((await value.refresh())?.revision).toBe(initial!.revision);
  sdk.callback!("TOKEN_REFRESHED", session("expired-private-sentinel", Date.now() / 1000 - 1));
  await expect(value.refresh()).rejects.toMatchObject({ kind: "unavailable" });
});

test("MFA enrollment status is read from verified provider factors, not token method history", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.listFactors.mockResolvedValue({
    data: { all: [{ id: "factor-id", factor_type: "totp", status: "verified" }] },
    error: null,
  });
  expect((await value.readSecurity()).required).toBe(true);
  sdk.getAuthenticatorAssuranceLevel.mockResolvedValue({
    data: { currentLevel: "aal2" },
    error: null,
  });
  expect((await value.readSecurity(true)).required).toBe(false);
});

test("factor removal always performs a new challenge and failed verification prevents removal", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.verify.mockResolvedValueOnce({ data: null, error: { message: "private-sentinel" } });
  await expect(value.verifyFactor("factor-id", "123456")).rejects.toMatchObject({
    kind: "invalid_code",
  });
  expect(sdk.unenroll).not.toHaveBeenCalled();
  sdk.getAuthenticatorAssuranceLevel.mockResolvedValue({
    data: { currentLevel: "aal2" },
    error: null,
  });
  await value.verifyFactor("factor-id", "234567");
  await value.removeFactor("factor-id");
  expect(sdk.challenge).toHaveBeenCalledTimes(2);
  expect(sdk.verify).toHaveBeenLastCalledWith({
    factorId: "factor-id",
    challengeId: "challenge-id",
    code: "234567",
  });
  expect(sdk.unenroll).toHaveBeenCalledWith({ factorId: "factor-id" });
});

test("explicit reauthentication signs into the same provider account and verifies MFA", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.listFactors.mockResolvedValue({
    data: { all: [{ id: "factor-id", factor_type: "totp", status: "verified" }] },
    error: null,
  });
  await value.reauthenticate("password-private-sentinel", "factor-id", "123456");
  expect(sdk.signInWithPassword).toHaveBeenCalledWith({
    email: "synthetic@example.invalid",
    password: "password-private-sentinel",
  });
  expect(sdk.verify).toHaveBeenCalledTimes(1);
});

test("enrollment returns only transient setup data and sanitized failures", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.enroll.mockResolvedValueOnce({
    data: {
      id: "factor-id",
      totp: { qr_code: "data:image/svg+xml;utf8,synthetic", secret: "setup-private-sentinel" },
    },
    error: null,
  });
  const enrollment = await value.enrollFactor();
  expect(enrollment.secret === "setup-private-sentinel").toBe(true);
  expect(sdk.enroll).toHaveBeenCalledWith({
    factorType: "totp",
    issuer: "greenApple",
  });
  sdk.enroll.mockRejectedValueOnce(new Error("setup-private-sentinel"));
  await expect(value.enrollFactor()).rejects.toMatchObject({ kind: "unavailable" });
});

test("discarding incomplete setup checks current provider status and cannot remove a verified factor", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.listFactors.mockResolvedValue({
    data: { all: [{ id: "factor-id", factor_type: "totp", status: "verified" }] },
    error: null,
  });
  await expect(value.discardFactor("factor-id")).rejects.toMatchObject({ kind: "unavailable" });
  expect(sdk.unenroll).not.toHaveBeenCalled();
  sdk.listFactors.mockResolvedValue({
    data: { all: [{ id: "factor-id", factor_type: "totp", status: "unverified" }] },
    error: null,
  });
  await value.discardFactor("factor-id");
  expect(sdk.unenroll).toHaveBeenCalledWith({ factorId: "factor-id" });
  expect(sdk.challenge).not.toHaveBeenCalled();
});

test("a successful challenge that does not elevate assurance cannot remove a verified factor", async () => {
  const value = adapter();
  await value.readCredential();
  await value.verifyFactor("factor-id", "123456");
  await expect(value.removeFactor("factor-id")).rejects.toMatchObject({ kind: "invalid_code" });
  expect(sdk.unenroll).not.toHaveBeenCalled();
});

test("provider removal needs a fresh verification of the same factor and consumes it", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.getAuthenticatorAssuranceLevel.mockResolvedValue({
    data: { currentLevel: "aal2" },
    error: null,
  });
  await expect(value.removeFactor("factor-id")).rejects.toMatchObject({ kind: "invalid_code" });
  await value.verifyFactor("factor-id", "123456");
  await value.removeFactor("factor-id");
  await expect(value.removeFactor("factor-id")).rejects.toMatchObject({ kind: "invalid_code" });
  expect(sdk.unenroll).toHaveBeenCalledTimes(1);
});

test("verified factor count includes provider factors beyond TOTP", async () => {
  const value = adapter();
  await value.readCredential();
  sdk.listFactors.mockResolvedValue({
    data: {
      all: [
        { id: "totp-id", factor_type: "totp", status: "verified" },
        { id: "phone-id", factor_type: "phone", status: "verified" },
        { id: "incomplete-id", factor_type: "totp", status: "unverified" },
      ],
    },
    error: null,
  });
  expect((await value.readSecurity()).verifiedCount).toBe(2);
});

test("Google starts a PKCE redirect to the given callback and exchanges only the code", async () => {
  const value = adapter();
  await value.startOAuth("https://app.example.invalid/auth/callback");
  expect(sdk.signInWithOAuth).toHaveBeenCalledWith({
    provider: "google",
    options: { redirectTo: "https://app.example.invalid/auth/callback" },
  });
  const credential = await value.exchangeCode("synthetic-code");
  expect(sdk.exchangeCodeForSession).toHaveBeenCalledWith("synthetic-code");
  expect(credential).toMatchObject({ principal: "provider-hint" });
});

test("Google start and exchange errors become one plain failure", async () => {
  const value = adapter();
  sdk.signInWithOAuth.mockResolvedValueOnce({ data: {}, error: new Error("provider-private") });
  await expect(value.startOAuth("https://app.example.invalid/auth/callback")).rejects.toMatchObject(
    { kind: "oauth_failed" },
  );
  sdk.exchangeCodeForSession.mockResolvedValueOnce({
    data: { session: null },
    error: Object.assign(new Error("provider-private"), { code: "flow_state_not_found" }),
  });
  await expect(value.exchangeCode("expired-code")).rejects.toMatchObject({ kind: "oauth_failed" });
  sdk.exchangeCodeForSession.mockRejectedValueOnce(new Error("AuthPKCECodeVerifierMissingError"));
  await expect(value.exchangeCode("other-browser")).rejects.toMatchObject({
    kind: "oauth_failed",
  });
});
