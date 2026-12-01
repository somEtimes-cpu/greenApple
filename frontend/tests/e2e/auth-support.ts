import { createHash } from "node:crypto";
import { test as base, expect, type BrowserContext, type Page, type Route } from "@playwright/test";

export const test = base;
// Best-effort safe diagnostics, not the artifact boundary: later callbacks and
// teardown can append errors. preserveOutput: never and file-level acceptance
// checks protect retention independently without suppressing failed status.
test.afterEach(async ({ page }, info) => {
  let presentation = -1;
  if (info.errors.length && !page.isClosed()) {
    try {
      presentation = await page.evaluate(() => {
        const text = document.body.textContent ?? "";
        return [
          "That email and password don’t match. Try again.",
          "We can’t verify sign-ins right now. Try again in a moment.",
          "Your account setup needs attention.",
          "Provider cleanup could not be confirmed.",
          "Sign-in isn’t available right now. Try again in a moment.",
          "Something went wrong loading your account.",
          "Sign-in isn’t set up correctly.",
          "Sign-in needs browser storage",
          "We couldn’t verify your session.",
          "Connecting securely…",
          "Sign in",
          "Sign out",
        ].findIndex((label) => text.includes(label));
      });
    } catch {
      presentation = -2;
    }
  }
  info.errors.splice(
    0,
    info.errors.length,
    ...info.errors.map((error) => {
      const location = error.stack?.match(
        /\/tests\/(?:e2e|backend)\/([a-z-]+\.spec\.ts):(\d+):\d+/,
      );
      const message = (error.message ?? "").replace(/\u001b\[[0-9;]*m/g, "");
      const scalars = message.match(
        /Expected:\s*(true|false|[0-9]+)\s+Received:\s*(true|false|[0-9]+)/,
      );
      const assertion = message.includes("strict mode violation")
        ? "ambiguous_locator"
        : scalars
          ? `scalar_${scalars[1]}_${scalars[2]}`
          : "failed";
      return {
        value: `browser_acceptance_failed${location ? ` at ${location[1]}:${location[2]}` : ""} presentation=${presentation} assertion=${assertion}`,
      };
    }),
  );
});
export { expect };

export const PASSWORD = "synthetic-password-private-sentinel";
export const PROVIDER = "https://synthetic.supabase.co";
export const OAUTH_CODE = "00000000-0000-4000-8000-0000000000c0";
export const actor = {
  id: "00000000-0000-4000-8000-000000000001",
  email: "synthetic@example.invalid",
  displayName: "Synthetic profile",
  ledgerId: "00000000-0000-4000-8000-000000000002",
  ledgerName: "Synthetic ledger",
};
export type MfaFixture = {
  id: string;
  friendly_name: string;
  factor_type: "totp";
  status: "verified" | "unverified";
  created_at: string;
  updated_at: string;
};
export type Actor = typeof actor & {
  factors?: MfaFixture[];
  accessToken?: string;
  expiresAt?: number;
  loginEmail?: string;
};

export function session(who: Actor = actor, revision = 1, aal: "aal1" | "aal2" = "aal1") {
  const expiresAt = who.expiresAt ?? Math.floor(Date.now() / 1000) + 3600;
  // SDK fixture only, not evidence of backend verification. Backend acceptance
  // supplies genuinely signed tokens instead; application code never decodes.
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const token =
    who.accessToken ??
    `${encode({ alg: "RS256", typ: "JWT" })}.${encode({ sub: who.id, exp: expiresAt, iat: expiresAt - 3600, aud: "authenticated", role: "authenticated", revision, aal })}.${encode("synthetic-signature")}`;
  return {
    access_token: token,
    refresh_token: `synthetic-refresh-${who.id}-${revision}`,
    token_type: "bearer",
    expires_in: 3600,
    expires_at: expiresAt,
    user: {
      id: who.id,
      email: who.email,
      aud: "authenticated",
      role: "authenticated",
      app_metadata: {},
      user_metadata: { display_name: who.displayName },
      created_at: "2026-01-01T00:00:00Z",
      identities: [],
      factors: who.factors ?? [],
    },
  };
}

export function me(who: Actor = actor) {
  return {
    user: { id: who.id, email: who.email, display_name: who.displayName },
    ledgers: [
      {
        id: who.ledgerId,
        name: who.ledgerName,
        role: "owner",
        base_currency: "USD",
        timezone: "America/Chicago",
      },
    ],
  };
}

export function gate() {
  let release!: () => void;
  const waiting = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { waiting, open: release };
}

export async function persistedCredential(page: Page, expected: string[]): Promise<boolean> {
  // Observe a native storage notification, never read SDK keys or inject a
  // session. Only a boolean leaves the browser; no storage snapshot is retained.
  const observer = await page.evaluateHandle((credentials) => {
    let complete!: (saved: boolean) => void;
    const result = new Promise<boolean>((resolve) => {
      complete = resolve;
    });
    function saved(event: StorageEvent) {
      if (credentials.some((credential) => event.newValue?.includes(credential))) {
        window.removeEventListener("storage", saved);
        complete(true);
      }
    }
    window.addEventListener("storage", saved);
    return {
      result,
      dispose() {
        window.removeEventListener("storage", saved);
        complete(false);
      },
    };
  }, expected);
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    // Bound observation with the runner's real clock: advancing the SDK's
    // context-wide fake clock must not time out a still-gated storage event.
    return await Promise.race([
      observer.evaluate((observation) => observation.result),
      new Promise<boolean>((resolve) => {
        timer = setTimeout(() => resolve(false), 5000);
      }),
    ]);
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
    await observer.evaluate((observation) => observation.dispose()).catch(() => undefined);
    await observer.dispose();
  }
}

export async function provider(context: BrowserContext, who: Actor = actor, origin = PROVIDER) {
  const calls = {
    login: 0,
    refresh: 0,
    logout: 0,
    unexpected: 0,
    cookies: 0,
    passwordCorrect: true,
    exchange: 0,
  };
  let current = session(who);
  const issuedTokens = new Set([current.access_token]);
  const controls = {
    calls,
    mfa: {
      enroll: 0,
      challenge: 0,
      verify: 0,
      remove: 0,
      verifyStatus: 200,
      factors: [...(who.factors ?? [])],
    },
    issuedTokens,
    get token() {
      return current.access_token;
    },
    loginStatus: 200,
    refreshStatus: 200,
    logoutStatus: 204,
    loginGate: undefined as ReturnType<typeof gate> | undefined,
    refreshGate: undefined as ReturnType<typeof gate> | undefined,
    logoutGate: undefined as ReturnType<typeof gate> | undefined,
    who,
    // The Google round trip: Supabase's /authorize answers straight back to redirect_to,
    // with a code or, when `error` is set, with Supabase's error parameters.
    oauth: {
      authorize: [] as URL[],
      error: undefined as string | undefined,
      verifierCorrect: true,
    },
  };
  await context.route(`${origin}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = {
      "access-control-allow-origin": "http://127.0.0.1:3103",
      "access-control-allow-headers":
        "authorization,apikey,content-type,x-client-info,x-supabase-api-version",
      "access-control-allow-methods": "POST,GET,DELETE,OPTIONS",
    };
    if (request.method() === "OPTIONS") {
      await route.fulfill({ status: 204, headers });
      return;
    }
    if (request.headers().cookie) calls.cookies += 1;
    if (url.pathname === "/auth/v1/authorize" && request.method() === "GET") {
      controls.oauth.authorize.push(url);
      const back = new URL(url.searchParams.get("redirect_to") ?? "http://invalid.invalid/");
      if (controls.oauth.error) {
        back.search = controls.oauth.error;
        back.hash = `${controls.oauth.error}&sb=`;
      } else back.searchParams.set("code", OAUTH_CODE);
      await route.fulfill({ status: 302, headers: { location: back.toString() } });
      return;
    }
    if (url.pathname === "/auth/v1/token" && url.searchParams.get("grant_type") === "pkce") {
      calls.exchange += 1;
      const body = request.postDataJSON() as Record<string, unknown>;
      const challenge = controls.oauth.authorize.at(-1)?.searchParams.get("code_challenge");
      controls.oauth.verifierCorrect &&=
        body.auth_code === OAUTH_CODE &&
        typeof body.code_verifier === "string" &&
        createHash("sha256").update(body.code_verifier).digest("base64url") === challenge;
      if (!controls.oauth.verifierCorrect) {
        await route.fulfill({
          status: 400,
          headers,
          json: { code: "bad_code_verifier", message: "provider-private-error-sentinel" },
        });
        return;
      }
      current = session(
        { ...controls.who, factors: controls.mfa.factors },
        calls.login + calls.refresh + calls.exchange,
      );
      issuedTokens.add(current.access_token);
      await route.fulfill({ status: 200, headers, json: current });
      return;
    }
    if (url.pathname === "/auth/v1/token") {
      const refresh = url.searchParams.get("grant_type") === "refresh_token";
      if (refresh) calls.refresh += 1;
      else calls.login += 1;
      const revision = calls.refresh + calls.login + calls.exchange;
      const currentWho = controls.who;
      if (refresh) await controls.refreshGate?.waiting;
      else {
        const body = request.postDataJSON() as Record<string, unknown>;
        calls.passwordCorrect &&=
          body.email === (currentWho.loginEmail ?? currentWho.email) && body.password === PASSWORD;
        await controls.loginGate?.waiting;
      }
      const status = refresh ? controls.refreshStatus : controls.loginStatus;
      if (status !== 200) {
        await route.fulfill({
          status,
          headers,
          json: {
            code:
              status === 400
                ? refresh
                  ? "refresh_token_not_found"
                  : "invalid_credentials"
                : "provider_outage",
            message: "provider-private-error-sentinel",
          },
        });
      } else {
        current = session({ ...currentWho, factors: controls.mfa.factors }, revision);
        issuedTokens.add(current.access_token);
        await route.fulfill({ status: 200, headers, json: current });
      }
    } else if (url.pathname === "/auth/v1/factors" && request.method() === "POST") {
      controls.mfa.enroll += 1;
      const factor: MfaFixture = {
        id: `00000000-0000-4000-8000-00000000010${controls.mfa.enroll}`,
        friendly_name: "Authenticator app",
        factor_type: "totp",
        status: "unverified",
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      };
      controls.mfa.factors.push(factor);
      await route.fulfill({
        status: 200,
        headers,
        json: {
          ...factor,
          type: "totp",
          totp: {
            qr_code: '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"></svg>',
            secret: "synthetic-setup-private-sentinel",
            uri: "otpauth://totp/synthetic",
          },
        },
      });
    } else if (/\/auth\/v1\/factors\/[^/]+\/challenge$/.test(url.pathname)) {
      controls.mfa.challenge += 1;
      await route.fulfill({
        status: 200,
        headers,
        json: {
          id: "synthetic-challenge",
          type: "totp",
          expires_at: Math.floor(Date.now() / 1000) + 300,
        },
      });
    } else if (/\/auth\/v1\/factors\/[^/]+\/verify$/.test(url.pathname)) {
      controls.mfa.verify += 1;
      if (controls.mfa.verifyStatus !== 200) {
        await route.fulfill({
          status: controls.mfa.verifyStatus,
          headers,
          json: { code: "mfa_verification_failed", message: "provider-private-error-sentinel" },
        });
      } else {
        const factor = controls.mfa.factors.find(
          (item) => item.id === url.pathname.split("/").at(-2),
        );
        if (factor) factor.status = "verified";
        current = session(
          { ...controls.who, factors: controls.mfa.factors },
          100 + controls.mfa.verify,
          "aal2",
        );
        issuedTokens.add(current.access_token);
        await route.fulfill({ status: 200, headers, json: current });
      }
    } else if (/\/auth\/v1\/factors\/[^/]+$/.test(url.pathname) && request.method() === "DELETE") {
      controls.mfa.remove += 1;
      controls.mfa.factors = controls.mfa.factors.filter(
        (factor) => factor.id !== url.pathname.split("/").at(-1),
      );
      await route.fulfill({ status: 200, headers, json: { id: url.pathname.split("/").at(-1) } });
    } else if (url.pathname === "/auth/v1/logout") {
      calls.logout += 1;
      await controls.logoutGate?.waiting;
      await route.fulfill({
        status: controls.logoutStatus,
        headers,
        ...(controls.logoutStatus === 204
          ? {}
          : { json: { message: "provider-private-error-sentinel" } }),
      });
    } else if (url.pathname === "/auth/v1/user")
      await route.fulfill({
        status: 200,
        headers,
        json: { ...current.user, factors: controls.mfa.factors },
      });
    else {
      calls.unexpected += 1;
      await route.abort();
    }
  });
  return controls;
}

export async function mockMe(
  context: BrowserContext,
  auth: Awaited<ReturnType<typeof provider>>,
  who: Actor = actor,
) {
  const controls = {
    calls: 0,
    bearerCorrect: true,
    forbiddenTokens: new Set<string>(),
    cookies: 0,
    status: 200,
    code: "identity_provider_unavailable",
    gate: undefined as ReturnType<typeof gate> | undefined,
    gatedCalls: undefined as Set<number> | undefined,
    gatedPage: undefined as Page | undefined,
    gateReached: false,
    who,
  };
  await context.route("**/api/v1/me", async (route: Route) => {
    controls.calls += 1;
    const bearer = route.request().headers().authorization ?? "";
    controls.bearerCorrect &&=
      bearer.startsWith("Bearer ") &&
      auth.issuedTokens.has(bearer.slice(7)) &&
      !controls.forbiddenTokens.has(bearer.slice(7));
    if (route.request().headers().cookie) controls.cookies += 1;
    const currentWho = controls.who;
    const status = controls.status;
    const gated = controls.gatedPage
      ? route.request().frame().page() === controls.gatedPage
      : !controls.gatedCalls || controls.gatedCalls.has(controls.calls);
    if (gated && controls.gate) {
      controls.gateReached = true;
      await controls.gate.waiting;
    }
    await route.fulfill({
      status,
      headers: { "cache-control": "no-store", "retry-after": "1" },
      json:
        status === 200
          ? me(currentWho)
          : {
              error: {
                code: controls.code,
                message: "backend-private-error-sentinel",
                details: {},
              },
            },
    });
  });
  return controls;
}

export async function login(page: Page, who: Actor = actor) {
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await page.getByLabel("Email").fill(who.loginEmail ?? who.email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByLabel("Password").press("Enter");
}

export function observeErrors(page: Page, privateValues: () => string[] = () => []) {
  const errors = { page: 0, csp: 0, sensitive: false };
  const sensitive = (text: string) =>
    [PASSWORD, "private-error-sentinel", "synthetic-refresh-", ...privateValues()].some((value) =>
      text.includes(value),
    );
  page.on("pageerror", (error) => {
    errors.page += 1;
    errors.sensitive ||= sensitive(error.message);
  });
  page.on("console", (message) => {
    const text = message.text();
    if (/Content Security Policy|Hydration failed|hydration mismatch/i.test(text)) errors.csp += 1;
    errors.sensitive ||= sensitive(text);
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

/** The Receipts destination: "Receipts" in the desktop sidebar, the "Add receipt" tab on phones. */
export function receiptsLink(page: Page, toReview?: number) {
  const count = toReview === undefined ? "" : `, ${toReview} to review`;
  return page
    .locator(".desktop-navigation, .mobile-navigation")
    .getByRole("link", { name: new RegExp(`^(Receipts|Add receipt)${count}$`) })
    .filter({ visible: true });
}

/** Today: the sidebar link on desktop, the ledger button at the top left on phones. */
export function todayLink(page: Page) {
  return page.viewportSize()!.width >= 1024
    ? page.locator(".desktop-navigation").getByRole("link", { name: "Today", exact: true })
    : page.locator(".top-bar-ledger");
}

/** The account menu button; its name is "Account" plus the signed-in email. */
export function accountMenu(page: Page) {
  // Phones reach the account from the Account tab; desktop from the sidebar menu.
  return page
    .getByRole("button", { name: /^Account(, |$)/ })
    .or(page.locator(".tab-bar").getByRole("link", { name: "Account", exact: true }));
}

/** Follows a link in the Account tab (phones) or the account menu (desktop). */
export async function openAccountLink(page: Page, name: string) {
  await accountMenu(page).click();
  await page
    .locator(".account-menu, .account-view")
    .getByRole("link", { name, exact: true })
    .click();
}

export async function signOutFromAccount(page: Page) {
  const signOut = page.getByRole("button", { name: "Sign out", exact: true });
  if (!(await signOut.isVisible())) await accountMenu(page).click();
  await signOut.click();
}

/** Clicks a desktop sidebar link that may be folded under "More", opening it if needed. */
export async function clickSidebarLink(page: Page, name: string) {
  const sidebar = page.locator(".desktop-navigation");
  const link = sidebar.getByRole("link", { name, exact: true });
  // The section redraws as the page changes, so retry until the link is showing.
  await expect(async () => {
    if (!(await link.isVisible())) await sidebar.locator(".navigation-more summary").click();
    await expect(link).toBeVisible({ timeout: 1000 });
  }).toPass();
  await link.click();
}
