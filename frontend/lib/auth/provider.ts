import { createClient, type AuthChangeEvent, type Session } from "@supabase/supabase-js";
import { readPublicAuthConfig } from "./config";

export class ProviderFailure extends Error {
  constructor(readonly kind: "unavailable" | "invalid_credentials" | "session_lost" | "disposed") {
    super(`provider_${kind}`);
    this.name = "ProviderFailure";
  }
}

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
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: false, debug: false },
    global: { fetch: providerFetch },
  });
  const sdk = client;
  references += 1;
  let disposed = false;
  let sequence = 0;
  let revision = 0;
  let held: Session | null = null;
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

  return {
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
