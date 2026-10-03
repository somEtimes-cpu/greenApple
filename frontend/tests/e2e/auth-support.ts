import { test as base, expect, type BrowserContext, type Page, type Route } from "@playwright/test";

export const test = base;
// Public TestInfo API; preserve the number of failures and failed status while
// removing payload-bearing messages/stacks before Playwright context teardown.
test.afterEach(({ context }, info) => {
  void context; // Playwright requires destructured fixture arguments.
  info.errors.splice(0, info.errors.length, ...info.errors.map((error) => {
    const location = error.stack?.match(/\/tests\/(?:e2e|backend)\/([a-z-]+\.spec\.ts):(\d+):\d+/);
    return { value: `browser_acceptance_failed${location ? ` at ${location[1]}:${location[2]}` : ""}` };
  }));
});
export { expect };

export const PASSWORD = "synthetic-password-private-sentinel";
export const PROVIDER = "https://synthetic.supabase.co";
export const actor = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "synthetic@example.invalid", displayName: "Synthetic profile",
  ledgerId: "00000000-0000-4000-8000-000000000002", ledgerName: "Synthetic ledger",
};
export type Actor = typeof actor & { accessToken?: string; expiresAt?: number };

export function session(who: Actor = actor, revision = 1) {
  const expiresAt = who.expiresAt ?? Math.floor(Date.now() / 1000) + 3600;
  // SDK fixture only, not evidence of backend verification. Backend acceptance
  // supplies genuinely signed tokens instead; application code never decodes.
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const token = who.accessToken ?? `${encode({ alg: "RS256", typ: "JWT" })}.${encode({ sub: who.id, exp: expiresAt, iat: expiresAt - 3600, aud: "authenticated", role: "authenticated", revision })}.${encode("synthetic-signature")}`;
  return {
    access_token: token, refresh_token: `synthetic-refresh-${who.id}-${revision}`, token_type: "bearer", expires_in: 3600, expires_at: expiresAt,
    user: { id: who.id, email: who.email, aud: "authenticated", role: "authenticated", app_metadata: {}, user_metadata: { display_name: who.displayName }, created_at: "2026-01-01T00:00:00Z", identities: [] },
  };
}

export function me(who: Actor = actor) {
  return { user: { id: who.id, email: who.email, display_name: who.displayName }, ledgers: [{ id: who.ledgerId, name: who.ledgerName, role: "owner", base_currency: "USD", timezone: "America/Chicago" }] };
}

export function gate() {
  let release!: () => void;
  const waiting = new Promise<void>((resolve) => { release = resolve; });
  return { waiting, open: release };
}

export async function provider(context: BrowserContext, who: Actor = actor) {
  const calls = { login: 0, refresh: 0, logout: 0, unexpected: 0, cookies: 0, passwordCorrect: true };
  let current = session(who);
  const controls = {
    calls, get token() { return current.access_token; },
    loginStatus: 200, refreshStatus: 200, logoutStatus: 204,
    loginGate: undefined as ReturnType<typeof gate> | undefined,
    refreshGate: undefined as ReturnType<typeof gate> | undefined,
    logoutGate: undefined as ReturnType<typeof gate> | undefined,
    who,
  };
  await context.route(`${PROVIDER}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = { "access-control-allow-origin": "http://127.0.0.1:3103", "access-control-allow-headers": "authorization,apikey,content-type,x-client-info,x-supabase-api-version", "access-control-allow-methods": "POST,GET,OPTIONS" };
    if (request.method() === "OPTIONS") { await route.fulfill({ status: 204, headers }); return; }
    if (request.headers().cookie) calls.cookies += 1;
    if (url.pathname === "/auth/v1/token") {
      const refresh = url.searchParams.get("grant_type") === "refresh_token";
      if (refresh) { calls.refresh += 1; await controls.refreshGate?.waiting; }
      else {
        calls.login += 1;
        const body = request.postDataJSON() as Record<string, unknown>;
        calls.passwordCorrect &&= body.email === controls.who.email && body.password === PASSWORD;
        await controls.loginGate?.waiting;
      }
      const status = refresh ? controls.refreshStatus : controls.loginStatus;
      if (status !== 200) {
        await route.fulfill({ status, headers, json: { code: status === 400 ? (refresh ? "refresh_token_not_found" : "invalid_credentials") : "provider_outage", message: "provider-private-error-sentinel" } });
      } else {
        current = session(controls.who, calls.refresh + calls.login);
        await route.fulfill({ status: 200, headers, json: current });
      }
    } else if (url.pathname === "/auth/v1/logout") {
      calls.logout += 1; await controls.logoutGate?.waiting;
      await route.fulfill({ status: controls.logoutStatus, headers, ...(controls.logoutStatus === 204 ? {} : { json: { message: "provider-private-error-sentinel" } }) });
    } else if (url.pathname === "/auth/v1/user") await route.fulfill({ status: 200, headers, json: current.user });
    else { calls.unexpected += 1; await route.abort(); }
  });
  return controls;
}

export async function mockMe(context: BrowserContext, auth: Awaited<ReturnType<typeof provider>>, who: Actor = actor) {
  const controls = { calls: 0, bearerCorrect: true, cookies: 0, status: 200, code: "identity_provider_unavailable", gate: undefined as ReturnType<typeof gate> | undefined, who };
  await context.route("**/api/v1/me", async (route: Route) => {
    controls.calls += 1;
    controls.bearerCorrect &&= route.request().headers().authorization === `Bearer ${auth.token}`;
    if (route.request().headers().cookie) controls.cookies += 1;
    const currentWho = controls.who;
    const status = controls.status;
    await controls.gate?.waiting;
    await route.fulfill({ status, headers: { "cache-control": "no-store", "retry-after": "1" }, json: status === 200 ? me(currentWho) : { error: { code: controls.code, message: "backend-private-error-sentinel", details: {} } } });
  });
  return controls;
}

export async function login(page: Page, who: Actor = actor) {
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await page.getByLabel("Email").fill(who.email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Password").press("Enter");
}

export function observeErrors(page: Page) {
  const errors = { page: 0, csp: 0, sensitive: false };
  page.on("pageerror", () => { errors.page += 1; });
  page.on("console", (message) => {
    const text = message.text();
    if (/Content Security Policy|Hydration failed|hydration mismatch/i.test(text)) errors.csp += 1;
    if (text.includes(PASSWORD) || text.includes("private-error-sentinel")) errors.sensitive = true;
  });
  return errors;
}

export async function assertPrivateValuesAbsent(page: Page, values: string[]) {
  const absent = await page.evaluate((needles) => {
    const html = document.documentElement.outerHTML;
    const text = document.body.textContent ?? "";
    return needles.every((value) => !html.includes(value) && !text.includes(value));
  }, values);
  expect(absent).toBe(true);
}
