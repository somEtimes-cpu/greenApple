import { createClient, type AuthChangeEvent, type Session } from "@supabase/supabase-js";
import { readPublicAuthConfig } from "./config";
import type { OAuthFailure } from "./oauth";

export class ProviderFailure extends Error {
  constructor(
    readonly kind:
      | "unavailable"
      | "invalid_credentials"
      | "session_lost"
      | "disposed"
      | "invalid_code"
      | OAuthFailure,
  ) {
    super(`provider_${kind}`);
    this.name = "ProviderFailure";
  }
}

export type MfaFactor = Readonly<{ id: string; name: string; verified: boolean }>;
export type MfaStatus = Readonly<{
  required: boolean;
  factors: MfaFactor[];
  verifiedCount: number;
}>;
export type MfaEnrollment = Readonly<{ id: string; qrCode: string; secret: string }>;

export type ProviderObservation = Readonly<{
  event: AuthChangeEvent;
  principal: string | null;
  revision: number;
  usable: boolean;
}>;

const safeCodes = new Set([
  "invalid_credentials",
  "email_not_confirmed",
  "user_banned",
  "session_not_found",
  "session_expired",
  "refresh_token_not_found",
  "refresh_token_already_used",
]);

// The SDK may log response errors itself. Scrub at its HTTP boundary, not just
// where application actions catch errors. Never change successful token payloads.
async function providerFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(input, {
      ...init,
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
    });
  } catch {
    throw new Error("provider_transport_unavailable");
  }
  if (response.status === 204 || response.status === 205) return response;
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return Response.json({ message: "provider_response_invalid" }, { status: 502 });
  }
  if (response.ok) return Response.json(body, { status: response.status });
  let code: string | undefined;
  if (
    body &&
    typeof body === "object" &&
    "code" in body &&
    typeof body.code === "string" &&
    safeCodes.has(body.code)
  )
    code = body.code;
  return new Response(
    JSON.stringify({ message: "provider_request_failed", code, error_code: code }),
    {
      status: response.status,
      headers: { "Content-Type": "application/json" },
    },
  );
}

let client: ReturnType<typeof createClient> | undefined;
let references = 0;

export function createProviderSession() {
  if (typeof window === "undefined") throw new Error("browser_session_required");
  const config = readPublicAuthConfig();
  client ??= createClient(config.url, config.publishableKey, {
    // PKCE: an OAuth redirect returns a one-time code, never tokens in the URL.
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: false,
      flowType: "pkce",
      debug: false,
    },
    global: { fetch: providerFetch },
  });
  const sdk = client;
  references += 1;
  let disposed = false;
  let sequence = 0;
  let revision = 0;
  let held: Session | null = null;
  let security: { revision: number; status: MfaStatus } | undefined;
  let verifiedFactor: { id: string; principal: string; at: number } | undefined;
  const listeners = new Set<(observation: ProviderObservation) => void>();

  function reconcile(session: Session | null) {
    if (session?.access_token !== held?.access_token || session?.user.id !== held?.user.id)
      revision += 1;
    held = session;
  }
  function usable() {
    return (
      !!held?.access_token &&
      typeof held.expires_at === "number" &&
      held.expires_at * 1000 > Date.now()
    );
  }
  function credential() {
    if (disposed) throw new ProviderFailure("disposed");
    if (!held) return null;
    if (!usable()) throw new ProviderFailure("unavailable");
    return Object.freeze({
      accessToken: held.access_token,
      principal: held.user.id,
      revision,
      expiresAt: held.expires_at! * 1000,
    });
  }
  const {
    data: { subscription },
  } = sdk.auth.onAuthStateChange((event, session) => {
    if (disposed || (event === "INITIAL_SESSION" && sequence !== 0)) return;
    sequence += 1;
    reconcile(session);
    const observation = Object.freeze({
      event,
      principal: held?.user.id ?? null,
      revision,
      usable: usable(),
    });
    for (const listener of listeners) listener(observation);
  });

  function failure(error: unknown, login = false): ProviderFailure {
    const code = error && typeof error === "object" && "code" in error ? error.code : undefined;
    if (
      login &&
      ["invalid_credentials", "email_not_confirmed", "user_banned"].includes(String(code))
    ) {
      return new ProviderFailure("invalid_credentials");
    }
    if (
      error &&
      typeof error === "object" &&
      "name" in error &&
      error.name === "AuthSessionMissingError"
    ) {
      return new ProviderFailure("session_lost");
    }
    return new ProviderFailure("unavailable");
  }

  async function readSecurity(fresh = false): Promise<MfaStatus> {
    if (disposed || !held) throw new ProviderFailure("session_lost");
    if (!fresh && security?.revision === revision) return security.status;
    const captured = revision;
    try {
      const listed = await sdk.auth.mfa.listFactors();
      if (listed.error) throw failure(listed.error);
      const assurance = await sdk.auth.mfa.getAuthenticatorAssuranceLevel();
      if (assurance.error) throw failure(assurance.error);
      if (disposed || captured !== revision) throw new ProviderFailure("unavailable");
      const factors = listed.data.all
        .filter((factor) => factor.factor_type === "totp")
        .map((factor) => ({
          id: factor.id,
          name: factor.friendly_name || "Authenticator app",
          verified: factor.status === "verified",
        }));
      const status = {
        verifiedCount: listed.data.all.filter((factor) => factor.status === "verified").length,
        required:
          listed.data.all.some((factor) => factor.status === "verified") &&
          assurance.data.currentLevel !== "aal2",
        factors,
      };
      security = { revision, status };
      return status;
    } catch (error) {
      throw error instanceof ProviderFailure ? error : failure(error);
    }
  }
  async function verifyFactor(factorId: string, code: string) {
    verifiedFactor = undefined;
    if (disposed || !held) throw new ProviderFailure("session_lost");
    if (!/^\d{6}$/.test(code)) throw new ProviderFailure("invalid_code");
    try {
      const challenge = await sdk.auth.mfa.challenge({ factorId });
      if (challenge.error) throw failure(challenge.error);
      const verified = await sdk.auth.mfa.verify({
        factorId,
        challengeId: challenge.data.id,
        code,
      });
      if (verified.error) throw new ProviderFailure("invalid_code");
      security = undefined;
      const latest = await sdk.auth.getSession();
      if (latest.error) throw failure(latest.error);
      reconcile(latest.data.session);
      if (!held) throw new ProviderFailure("session_lost");
      verifiedFactor = { id: factorId, principal: held.user.id, at: Date.now() };
    } catch (error) {
      throw error instanceof ProviderFailure ? error : failure(error);
    }
  }

  return {
    readSecurity,
    verifyFactor,
    async enrollFactor(): Promise<MfaEnrollment> {
      if (disposed || !held) throw new ProviderFailure("session_lost");
      try {
        const { data, error } = await sdk.auth.mfa.enroll({
          factorType: "totp",
          issuer: "greenApple",
        });
        if (error) throw failure(error);
        security = undefined;
        return { id: data.id, qrCode: data.totp.qr_code, secret: data.totp.secret };
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async discardFactor(factorId: string) {
      if (disposed || !held) throw new ProviderFailure("session_lost");
      const captured = revision;
      try {
        const { data, error } = await sdk.auth.mfa.listFactors();
        if (error) throw failure(error);
        const factor = data.all.find((value) => value.id === factorId);
        if (
          disposed ||
          captured !== revision ||
          !factor ||
          factor.status !== "unverified" ||
          factor.factor_type !== "totp"
        )
          throw new ProviderFailure("unavailable");
        const removed = await sdk.auth.mfa.unenroll({ factorId });
        if (removed.error) throw failure(removed.error);
        security = undefined;
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async removeFactor(factorId: string) {
      // Verification and removal are split so the coordinator can persist policy in between.
      const verified = verifiedFactor;
      verifiedFactor = undefined;
      if (
        disposed ||
        !held ||
        verified?.id !== factorId ||
        verified.principal !== held.user.id ||
        Date.now() - verified.at >= 300_000
      )
        throw new ProviderFailure("invalid_code");
      try {
        const assurance = await sdk.auth.mfa.getAuthenticatorAssuranceLevel();
        if (assurance.error) throw failure(assurance.error);
        if (assurance.data.currentLevel !== "aal2") throw new ProviderFailure("invalid_code");
        const { error } = await sdk.auth.mfa.unenroll({ factorId });
        if (error) throw failure(error);
        security = undefined;
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async reauthenticate(password: string, factorId?: string, code?: string) {
      const email = held?.user.email;
      const principal = held?.user.id;
      if (disposed || !email) throw new ProviderFailure("session_lost");
      try {
        const { data, error } = await sdk.auth.signInWithPassword({ email, password });
        if (error) throw failure(error, true);
        if (data.session?.user.id !== principal) throw new ProviderFailure("session_lost");
        reconcile(data.session);
        const status = await readSecurity(true);
        if (status.required) {
          if (
            !factorId ||
            !code ||
            !status.factors.some((factor) => factor.id === factorId && factor.verified)
          )
            throw new ProviderFailure("invalid_code");
          await verifyFactor(factorId, code);
        }
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error, true);
      }
    },
    subscribe(listener: (observation: ProviderObservation) => void) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    async readCredential() {
      const before = sequence;
      try {
        const { data, error } = await sdk.auth.getSession();
        if (before !== sequence) return credential();
        if (error) throw failure(error);
        reconcile(data.session);
        return credential();
      } catch (error) {
        if (before !== sequence || usable()) return credential();
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async signIn(email: string, password: string) {
      if (disposed) throw new ProviderFailure("disposed");
      const before = sequence;
      try {
        const { data, error } = await sdk.auth.signInWithPassword({ email, password });
        if (error) throw failure(error, true);
        if (before === sequence) reconcile(data.session);
        return credential();
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error, true);
      }
    },
    /** Leaves the page for Google; the SDK keeps the PKCE verifier in storage. */
    async startOAuth(redirectTo: string) {
      if (disposed) throw new ProviderFailure("disposed");
      try {
        const { error } = await sdk.auth.signInWithOAuth({
          provider: "google",
          options: { redirectTo },
        });
        if (error) throw new ProviderFailure("oauth_failed");
      } catch (error) {
        throw error instanceof ProviderFailure ? error : new ProviderFailure("oauth_failed");
      }
    },
    async exchangeCode(code: string) {
      if (disposed) throw new ProviderFailure("disposed");
      const before = sequence;
      try {
        const { data, error } = await sdk.auth.exchangeCodeForSession(code);
        if (error) throw new ProviderFailure("oauth_failed");
        if (before === sequence) reconcile(data.session);
        return credential();
      } catch (error) {
        throw error instanceof ProviderFailure ? error : new ProviderFailure("oauth_failed");
      }
    },
    async refresh() {
      if (disposed) throw new ProviderFailure("disposed");
      const before = sequence;
      try {
        const { data, error } = await sdk.auth.refreshSession();
        if (error) throw failure(error);
        if (before === sequence) reconcile(data.session);
        return credential();
      } catch (error) {
        if (usable()) return credential();
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async signOut() {
      if (disposed) throw new ProviderFailure("disposed");
      try {
        const { error } = await sdk.auth.signOut({ scope: "local" });
        if (error) throw failure(error);
        reconcile(null);
      } catch (error) {
        throw error instanceof ProviderFailure ? error : failure(error);
      }
    },
    async dispose() {
      if (disposed) return;
      disposed = true;
      held = null;
      listeners.clear();
      subscription.unsubscribe();
      references -= 1;
      if (references === 0) {
        client = undefined;
        try {
          await sdk.auth.dispose();
        } catch {
          /* Cleanup errors contain no useful UI information. */
        }
      }
    },
  };
}
