import { useSyncExternalStore } from "react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MfaChallenge } from "../../features/account/security";
import { ProviderFailure } from "../../lib/auth/provider";
import { createSessionCoordinator } from "../../lib/auth/session";
import { deferred, ledger } from "./evidence-support";

const control = vi.hoisted(() => ({
  coordinator: null as unknown as ReturnType<typeof createSessionCoordinator>,
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    ...control.coordinator,
    state: useSyncExternalStore(control.coordinator.subscribe, control.coordinator.getSnapshot),
  }),
}));

const factor = {
  id: "00000000-0000-4000-8000-000000000101",
  friendly_name: "Authenticator app",
  factor_type: "totp",
  status: "verified",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};
const user = { id: "00000000-0000-4000-8000-000000000001", email: "synthetic@example.invalid" };
function session(aal: "aal1" | "aal2") {
  const exp = Math.floor(Date.now() / 1000) + 3600;
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  return {
    access_token: `${encode({ alg: "RS256", typ: "JWT" })}.${encode({ sub: user.id, exp, iat: exp - 3600, aud: "authenticated", role: "authenticated", aal })}.${encode("synthetic-signature")}`,
    refresh_token: "synthetic-refresh-private-sentinel",
    token_type: "bearer",
    expires_in: 3600,
    expires_at: exp,
    user: { ...user, aud: "authenticated", role: "authenticated", factors: [factor] },
  };
}

let verifyStatus: number;
let verification: ReturnType<typeof deferred<void>> | undefined;
let verifyCalls: number;
let backendCalls: string[];
let current: ReturnType<typeof session>;
let elevated: boolean;

beforeEach(() => {
  const storage = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => storage.set(key, value),
    removeItem: (key: string) => storage.delete(key),
  });
  vi.stubGlobal(
    "BroadcastChannel",
    class {
      addEventListener() {}
      postMessage() {}
      close() {}
    },
  );
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  verifyStatus = 422;
  verification = undefined;
  verifyCalls = 0;
  backendCalls = [];
  current = session("aal1");
  elevated = false;
  // Mirror the browser fixture at the HTTP boundary; the installed Supabase SDK stays real.
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const path = new URL(input, "http://localhost").pathname;
      if (path.startsWith("/api/v1/")) {
        backendCalls.push(path);
        expect(elevated).toBe(true);
        return path === "/api/v1/me/mfa"
          ? new Response(null, { status: 204 })
          : Response.json({ user: { ...user, display_name: null }, ledgers: [ledger] });
      }
      if (path === "/auth/v1/token") return Response.json(current);
      if (path === "/auth/v1/user") return Response.json(current.user);
      if (path.endsWith("/challenge"))
        return Response.json({
          id: "synthetic-challenge",
          type: "totp",
          expires_at: Date.now() / 1000 + 300,
        });
      if (path.endsWith("/verify")) {
        verifyCalls += 1;
        await verification?.promise;
        if (verifyStatus !== 200)
          return Response.json(
            { code: "mfa_verification_failed", message: "provider-private-error-sentinel" },
            { status: verifyStatus },
          );
        current = session("aal2");
        elevated = true;
        return Response.json(current);
      }
      if (path === "/auth/v1/logout") return new Response(null, { status: 204 });
      throw new Error("unexpected_synthetic_auth_request");
    }),
  );
  control.coordinator = createSessionCoordinator();
  control.coordinator.start();
});
afterEach(async () => {
  cleanup();
  control.coordinator.dispose();
  await Promise.resolve();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

async function signIn() {
  await vi.waitFor(() => expect(control.coordinator.getSnapshot().tag).toBe("unauthenticated"));
  await control.coordinator.signIn(user.email, "synthetic-password-private-sentinel");
  await vi.waitFor(() => expect(control.coordinator.getSnapshot().tag).toBe("mfa_required"));
  expect(control.coordinator.getSnapshot().pending).toBe(false);
  expect(backendCalls).toEqual([]);
}
function challenge() {
  render(
    <MfaChallenge factors={[{ id: factor.id, name: factor.friendly_name, verified: true }]} />,
  );
  return screen.getByRole("textbox", { name: "Authenticator code" }) as HTMLInputElement;
}

test("HTTP 422 rejects with a typed error, releases the mutation and keeps ledger bootstrap gated", async () => {
  await signIn();
  await expect(control.coordinator.verifyFactor(factor.id, "123456")).rejects.toEqual(
    new ProviderFailure("invalid_code"),
  );
  expect(verifyCalls).toBe(1);
  expect(control.coordinator.getSnapshot()).toMatchObject({ tag: "mfa_required", pending: false });
  expect(backendCalls).toEqual([]);
  verifyStatus = 200;
  await control.coordinator.verifyFactor(factor.id, "234567");
  await vi.waitFor(() => expect(control.coordinator.getSnapshot().tag).toBe("authenticated"));
  expect(verifyCalls).toBe(2);
  expect(backendCalls).toEqual(["/api/v1/me/mfa", "/api/v1/me", "/api/v1/me/mfa"]);
});

test("a rejected HTTP verification clears the code and allows a second entry", async () => {
  await signIn();
  const code = challenge();
  fireEvent.change(code, { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and continue" }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toBe(
    "That code didn’t work. Enter a fresh one from your authenticator app.",
  );
  expect(verifyCalls).toBe(1);
  expect(code.disabled || code.readOnly).toBe(false);
  expect(code.value.length).toBe(0);
  expect(backendCalls).toEqual([]);
  fireEvent.change(code, { target: { value: "234567" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and continue" }));
  await vi.waitFor(() => expect(verifyCalls).toBe(2));
  await vi.waitFor(() => expect(code.disabled).toBe(false));
  expect(backendCalls).toEqual([]);
});

test("sign-out remains usable during verification and late success cannot bootstrap", async () => {
  await signIn();
  verification = deferred<void>();
  const code = challenge();
  fireEvent.change(code, { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Verify and continue" }));
  await vi.waitFor(() => expect(verifyCalls).toBe(1));
  const signOut = screen.getByRole("button", { name: "Sign out" }) as HTMLButtonElement;
  try {
    expect(code.disabled).toBe(true);
    expect(signOut.disabled).toBe(false);
    fireEvent.click(signOut);
    expect(control.coordinator.getSnapshot().tag).toBe("unauthenticated");
  } finally {
    verifyStatus = 200;
    await act(async () => verification!.resolve());
  }
  await vi.waitFor(() => expect(control.coordinator.getSnapshot().pending).toBe(false));
  expect(control.coordinator.getSnapshot().tag).toBe("unauthenticated");
  expect(backendCalls).toEqual([]);
});
