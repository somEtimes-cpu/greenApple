import { createServer, type Server } from "node:http";
import {
  signOutFromAccount,
  actor,
  assertPrivateValuesAbsent,
  expect,
  gate,
  login,
  mockMe,
  observeErrors,
  PASSWORD,
  persistedCredential,
  provider,
  session,
  test,
} from "./auth-support";
import { mockReferences } from "./transaction-support";

test.beforeEach(async ({ context }) => {
  await mockReferences(context);
  await context.route(
    /\/api\/v1\/ledgers\/[^/]+\/(?:reports\/monthly|monthly-targets|transactions|evidence\/bundles)(?:\?|$)/,
    (route) => {
      const url = new URL(route.request().url());
      const month = url.searchParams.get("month");
      const json = url.pathname.endsWith("reports/monthly")
        ? { month, transaction_count: "0", currencies: [] }
        : url.pathname.endsWith("monthly-targets")
          ? { month, currency: url.searchParams.get("currency"), target: null }
          : url.pathname.endsWith("transactions")
            ? { transactions: [], next_cursor: null }
            : { items: [], next_cursor: null };
      return route.fulfill({ headers: { "cache-control": "no-store" }, json });
    },
  );
});

let upstream: Server;
let sink: Server;
let sinkCalls = 0;

// The build fixes the backend at 127.0.0.1:8103, so this file's desktop and mobile
// runs cannot hold the port at the same time: wait for the other worker to release it.
async function listenWhenFree(server: Server, port: number) {
  for (;;) {
    const error = await new Promise<NodeJS.ErrnoException | undefined>((resolve) => {
      server.once("error", resolve);
      server.listen(port, "127.0.0.1", () => {
        server.off("error", resolve);
        resolve(undefined);
      });
    });
    if (!error) return;
    if (error.code !== "EADDRINUSE") throw error;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
}

test.beforeAll(async () => {
  test.setTimeout(300_000);
  sink = createServer((_request, response) => {
    sinkCalls += 1;
    response.end();
  });
  await new Promise<void>((resolve) => sink.listen(0, "127.0.0.1", resolve));
  const sinkAddress = sink.address();
  if (!sinkAddress || typeof sinkAddress === "string") throw new Error("test_server_unavailable");
  upstream = createServer((request, response) => {
    if (request.url === "/api/v1/_test/redirect") {
      response.writeHead(302, { location: `http://127.0.0.1:${sinkAddress.port}/sink` });
      response.end();
    } else {
      response.writeHead(401, {
        "cache-control": "no-store",
        "www-authenticate": "Bearer",
        "content-type": "application/json",
      });
      response.end(
        JSON.stringify({
          error: {
            code: "authentication_required",
            message: "Authentication required",
            details: {},
          },
        }),
      );
    }
  });
  await listenWhenFree(upstream, 8103);
});
test.afterAll(async () => {
  await Promise.all(
    [upstream, sink].map(
      (server) =>
        new Promise<void>((resolve) => {
          server.closeAllConnections();
          server.close(() => resolve());
        }),
    ),
  );
});

test("SDK login waits for me, renders shell, and clears before logout completes", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  const backend = await mockMe(context, auth);
  const bootstrap = gate();
  backend.gate = bootstrap;
  const cleanup = gate();
  auth.logoutGate = cleanup;
  try {
    await page.goto("/login");
    await login(page);
    await expect.poll(() => backend.calls).toBe(1);
    await expect(page.getByRole("status")).toHaveText("Connecting securely…");
    expect(new URL(page.url()).pathname).toBe("/login");
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    bootstrap.open();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    await expect(page).toHaveURL("/");
    expect(auth.calls.login).toBe(1);
    expect(auth.calls.passwordCorrect).toBe(true);
    expect(backend.bearerCorrect).toBe(true);
    expect(backend.cookies + auth.calls.cookies + auth.calls.unexpected).toBe(0);
    await assertPrivateValuesAbsent(page, [PASSWORD, auth.token]);
    await signOutFromAccount(page);
    await expect.poll(() => auth.calls.logout).toBe(1);
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    await expect(page).toHaveURL("/login");
    await assertPrivateValuesAbsent(page, [
      actor.displayName,
      actor.ledgerName,
      PASSWORD,
      auth.token,
    ]);
    cleanup.open();
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    expect(errors.page + errors.csp).toBe(0);
    expect(errors.sensitive).toBe(false);
  } finally {
    bootstrap.open();
    cleanup.open();
  }
});

test("malformed native logout barrier fails closed across a persisted SDK reload", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  await page.evaluate(() =>
    window.localStorage.setItem(
      "greenapple:logout:https://synthetic.supabase.co",
      "malformed-private-error-sentinel",
    ),
  );
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "Sign-in needs browser storage",
  );
  expect(await page.locator(".top-bar-ledger").count()).toBe(0);
  expect(backend.calls).toBe(1);
  expect(auth.calls.login).toBe(1);
  await assertPrivateValuesAbsent(page, [auth.token, PASSWORD, "malformed-private-error-sentinel"]);
});

test("native barrier write failure hides the shell and cannot restore it", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  // Fault the browser storage API only, not SDK/application state. Other SDK
  // keys still use the native method; this fault remains on reload.
  await page.addInitScript(() => {
    const native = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith("greenapple:logout:"))
        throw new DOMException("storage-private-error-sentinel", "QuotaExceededError");
      return native.call(this, key, value);
    };
  });
  await page.evaluate(() => {
    const native = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith("greenapple:logout:"))
        throw new DOMException("storage-private-error-sentinel", "QuotaExceededError");
      return native.call(this, key, value);
    };
  });
  await signOutFromAccount(page);
  await expect(page.locator(".top-bar-ledger")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "Sign-in needs browser storage",
  );
  expect(backend.calls).toBe(1);
  await assertPrivateValuesAbsent(page, [PASSWORD, auth.token, "storage-private-error-sentinel"]);
  expect(errors.sensitive).toBe(false);
});

test("startup probe cannot erase a concurrent logout with persisted SDK credentials", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  const restored = await context.newPage();
  const errors = observeErrors(restored, () => [...auth.issuedTokens]);
  await restored.addInitScript(() => {
    const native = Storage.prototype.setItem;
    let competing = false;
    Storage.prototype.setItem = function (key, data) {
      // Simulate the competing native storage write at the vulnerable boundary,
      // not an SDK/session injection or an application-state override.
      if (!competing && key.startsWith("greenapple:logout:")) {
        competing = true;
        native.call(
          this,
          "greenapple:logout:https://synthetic.supabase.co",
          JSON.stringify({ revision: "newer-startup-denial", blocked: true }),
        );
      }
      return native.call(this, key, data);
    };
  });
  await restored.goto("/");
  await expect(restored.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  expect(
    await restored.evaluate(() => {
      const value = JSON.parse(
        localStorage.getItem("greenapple:logout:https://synthetic.supabase.co")!,
      );
      return value.revision === "newer-startup-denial" && value.blocked === true;
    }),
  ).toBe(true);
  expect(backend.calls).toBe(1);
  await restored.reload();
  await expect(restored.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  expect(backend.calls).toBe(1);
  await assertPrivateValuesAbsent(restored, [
    auth.token,
    PASSWORD,
    actor.displayName,
    actor.ledgerName,
  ]);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("login acknowledgement cannot erase a concurrent logout after failed cleanup", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  auth.logoutStatus = 503;
  await signOutFromAccount(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await page.evaluate(() => {
    const key = "greenapple:logout:https://synthetic.supabase.co";
    const native = Storage.prototype.setItem;
    let competing = false;
    Storage.prototype.setItem = function (name, data) {
      if (!competing && (name === key || name === `${key}:reopen`)) {
        competing = true;
        native.call(this, key, JSON.stringify({ revision: "newer-login-denial", blocked: true }));
      }
      return native.call(this, name, data);
    };
  });
  await login(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  expect(
    await page.evaluate(() => {
      const value = JSON.parse(
        localStorage.getItem("greenapple:logout:https://synthetic.supabase.co")!,
      );
      return value.revision === "newer-login-denial" && value.blocked === true;
    }),
  ).toBe(true);
  expect(backend.calls).toBe(1);
  await page.reload();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  expect(backend.calls).toBe(1);
  await assertPrivateValuesAbsent(page, [
    auth.token,
    PASSWORD,
    actor.displayName,
    actor.ledgerName,
  ]);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("foreground lifecycle requires a fresh owned me before exposing the shell", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  const restore = gate();
  backend.gate = restore;
  try {
    // Native lifecycle notifications, without an application coordinator hook.
    await page.evaluate(() => {
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
      document.dispatchEvent(new Event("visibilitychange"));
      Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
      document.dispatchEvent(new Event("visibilitychange"));
      delete (document as unknown as { visibilityState?: string }).visibilityState;
    });
    await expect.poll(() => backend.calls).toBe(2);
    await expect(page.getByRole("status")).toHaveText("Connecting securely…");
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    restore.open();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(auth.calls.login).toBe(1);
    expect(backend.bearerCorrect).toBe(true);
  } finally {
    restore.open();
  }
});

test("actual rewrite retains challenge/status/no-store and does not follow an upstream redirect", async ({
  request,
}) => {
  const response = await request.get("/api/v1/_test/challenge");
  expect(response.status()).toBe(401);
  expect(
    response.headers()["www-authenticate"] === "Bearer" &&
      response.headers()["cache-control"] === "no-store",
  ).toBe(true);
  const before = sinkCalls;
  // Transport-only probe, not authentication proof: no real credential here.
  const redirect = await request.get("/api/v1/_test/redirect", {
    headers: { Authorization: "Bearer synthetic-transport-test" },
    maxRedirects: 0,
  });
  expect(redirect.status()).toBe(302);
  expect(sinkCalls).toBe(before);
});

test("persisted SDK session reload requires a fresh me before shell", async ({ page, context }) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  const restored = gate();
  backend.gate = restored;
  try {
    await page.reload();
    await expect.poll(() => backend.calls).toBe(2);
    await expect(page.getByRole("status")).toHaveText("Connecting securely…");
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    restored.open();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(auth.calls.login).toBe(1);
    expect(backend.bearerCorrect).toBe(true);
  } finally {
    restored.open();
  }
});

for (const cleanup of ["success", "failure"])
  test(`login outage after logout preserves denial and actionable feedback (${cleanup})`, async ({
    page,
    context,
  }) => {
    const auth = await provider(context);
    const backend = await mockMe(context, auth);
    const errors = observeErrors(page, () => [...auth.issuedTokens]);
    await page.goto("/login");
    await login(page);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    auth.logoutStatus = cleanup === "failure" ? 503 : 204;
    await signOutFromAccount(page);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    const barrier = await page.evaluate(() =>
      localStorage.getItem("greenapple:logout:https://synthetic.supabase.co"),
    );
    auth.loginStatus = 503;
    await login(page);
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(
      "Sign-in isn’t available right now. Try again in a moment.",
    );
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    expect(await page.getByLabel("Password").count()).toBe(0);
    expect(
      (await page.evaluate(() =>
        localStorage.getItem("greenapple:logout:https://synthetic.supabase.co"),
      )) === barrier,
    ).toBe(true);
    expect(backend.calls).toBe(1);
    await assertPrivateValuesAbsent(page, [
      PASSWORD,
      auth.token,
      actor.displayName,
      actor.ledgerName,
      "provider-private-error-sentinel",
    ]);
    await page.getByRole("button", { name: "Retry", exact: true }).click();
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    auth.loginStatus = 200;
    await login(page);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(backend.calls).toBe(2);
    expect(errors.page + errors.csp).toBe(0);
    expect(errors.sensitive).toBe(false);
  });

test("invalid credentials are fixed text and clear the password", async ({ page, context }) => {
  const errors = observeErrors(page);
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  auth.loginStatus = 400;
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("main").getByRole("alert")).toHaveText(
    "That email and password don’t match. Try again.",
  );
  expect((await page.getByLabel("Password").inputValue()).length).toBe(0);
  expect(auth.calls.login).toBe(1);
  expect(backend.calls).toBe(0);
  await assertPrivateValuesAbsent(page, [PASSWORD, auth.token, "provider-private-error-sentinel"]);
  expect(errors.sensitive).toBe(false);
});

for (const status of [503, 409])
  test(`stable backend recovery requires explicit retry (${status})`, async ({ page, context }) => {
    const auth = await provider(context);
    const backend = await mockMe(context, auth);
    backend.status = status;
    backend.code = status === 503 ? "identity_provider_unavailable" : "provisioning_state_conflict";
    await page.goto("/login");
    await login(page);
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(
      status === 503
        ? "We can’t verify sign-ins right now. Try again in a moment."
        : "Your account setup needs attention.",
    );
    expect(new URL(page.url()).pathname).toBe("/login");
    expect(backend.calls).toBe(1);
    backend.status = 200;
    await expect(page.getByRole("button", { name: "Retry" })).toBeEnabled();
    await page.getByRole("button", { name: "Retry" }).click();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(backend.calls).toBe(2);
    expect(auth.calls.login).toBe(1);
    expect(auth.calls.refresh).toBe(0);
    await assertPrivateValuesAbsent(page, [PASSWORD, auth.token, "backend-private-error-sentinel"]);
  });

test("native SDK two-tab login/logout discards a deferred other-tab bootstrap", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const stale = gate();
  backend.gate = stale;
  backend.gatedPage = page;
  const other = await context.newPage();
  try {
    await page.goto("/login");
    await other.goto("/login");
    await login(page);
    await expect.poll(() => backend.gateReached).toBe(true);
    await expect.poll(() => backend.calls).toBe(2);
    await expect(other.locator(".top-bar-ledger")).toBeVisible();
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    await signOutFromAccount(other);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    stale.open();
    await expect(other.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    expect(backend.calls).toBe(2);
    expect(auth.calls.logout).toBe(1);
    await assertPrivateValuesAbsent(page, [
      actor.displayName,
      actor.ledgerName,
      auth.token,
      PASSWORD,
    ]);
  } finally {
    stale.open();
    await other.close();
  }
});

test("SDK account replacement owns me despite colliding profile metadata", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const stale = gate();
  backend.gate = stale;
  backend.gatedCalls = new Set([1]);
  const other = await context.newPage();
  const replacement = {
    ...actor,
    id: "00000000-0000-4000-8000-000000000003",
    ledgerId: "00000000-0000-4000-8000-000000000004",
    ledgerName: "Replacement ledger",
  };
  try {
    await page.goto("/login");
    await login(page);
    await expect.poll(() => backend.calls).toBe(1);
    auth.who = replacement;
    backend.who = replacement;
    await other.goto("/login");
    // This tab restores A first. Log out via its real SDK, then explicitly sign
    // in B; metadata collisions never establish session identity.
    await expect(other.locator(".top-bar-ledger")).toBeVisible();
    await signOutFromAccount(other);
    await login(other, replacement);
    await expect(other.locator(".top-bar-ledger")).toContainText(replacement.ledgerName);
    stale.open();
    await expect(page.locator(".top-bar-ledger")).toContainText(replacement.ledgerName);
    expect(await page.getByText(actor.ledgerName, { exact: true }).count()).toBe(0);
    expect(auth.calls.login).toBe(2);
  } finally {
    stale.open();
    await other.close();
  }
});

for (const outcome of ["reject", "hang"])
  test(`failed SDK logout barrier survives reload (${outcome})`, async ({ page, context }) => {
    const hanging = outcome === "hang";
    await page.clock.install();
    const auth = await provider(context);
    const backend = await mockMe(context, auth);
    const cleanup = gate();
    await page.goto("/login");
    await login(page);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    if (hanging) auth.logoutGate = cleanup;
    else auth.logoutStatus = 503;
    try {
      await signOutFromAccount(page);
      await expect.poll(() => auth.calls.logout).toBe(1);
      if (hanging) await page.clock.runFor(20_001);
      await expect(page.getByRole("main").getByRole("alert")).toContainText(
        "Provider cleanup could not be confirmed.",
      );
      const before = backend.calls;
      await page.reload();
      await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
      expect(await page.locator(".top-bar-ledger").count()).toBe(0);
      expect(backend.calls).toBe(before);
      cleanup.open();
      auth.logoutGate = undefined;
      auth.logoutStatus = 204;
      await login(page);
      await expect(page.locator(".top-bar-ledger")).toBeVisible();
      expect(backend.calls).toBe(before + 1);
    } finally {
      cleanup.open();
    }
  });

test("ordinary SDK refresh preserves the continuously mounted shell in both tabs", async ({
  page,
  context,
}) => {
  await page.clock.install();
  const auth = await provider(context, {
    ...actor,
    expiresAt: Math.floor(Date.now() / 1000) + 180,
  });
  const backend = await mockMe(context, auth);
  const other = await context.newPage();
  const refresh = gate();
  auth.refreshGate = refresh;
  try {
    await other.clock.install();
    await page.goto("/login");
    await other.goto("/login");
    await login(page);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    await expect(other.locator(".top-bar-ledger")).toBeVisible();
    const firstShell = await page.locator(".top-bar-ledger").elementHandle();
    const secondShell = await other.locator(".top-bar-ledger").elementHandle();
    const before = backend.calls;
    const oldToken = auth.token;
    auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
    const persisted = persistedCredential(other, [
      session(auth.who, 2).access_token,
      session(auth.who, 3).access_token,
    ]);
    await other.evaluate(() => true); // Same-page RPC ordering installs the listener first.
    await page.clock.runFor(90_001);
    // Clock is browser-context scoped; both real SDK tab tickers encounter the
    // threshold. No application refresh mutex is added around the SDK.
    await expect.poll(() => auth.calls.refresh).toBe(2);
    expect(await firstShell!.evaluate((element) => element.isConnected)).toBe(true);
    refresh.open();
    expect(await persisted).toBe(true);
    await expect.poll(() => auth.token !== oldToken).toBe(true);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    await expect(other.locator(".top-bar-ledger")).toBeVisible();
    expect(await firstShell!.evaluate((element) => element.isConnected)).toBe(true);
    expect(await secondShell!.evaluate((element) => element.isConnected)).toBe(true);
    expect(backend.calls).toBe(before);
    backend.forbiddenTokens.add(oldToken);
    await page.reload();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(backend.calls).toBe(before + 1);
    expect(backend.bearerCorrect).toBe(true);
  } finally {
    refresh.open();
    await other.close();
  }
});

test("SDK refresh replaces an initial bootstrap credential without accepting its stale response", async ({
  page,
  context,
}) => {
  await page.clock.install();
  const auth = await provider(context, {
    ...actor,
    expiresAt: Math.floor(Date.now() / 1000) + 125,
  });
  const backend = await mockMe(context, auth);
  const stale = gate();
  backend.gate = stale;
  backend.gatedCalls = new Set([1]);
  try {
    await page.goto("/login");
    // The SDK starts its 30 s refresh ticker when the client initializes after
    // hydration; advancing the clock before that pushes the tick past this test.
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    await page.clock.runFor(25_000);
    await login(page);
    await expect.poll(() => backend.calls).toBe(1);
    auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
    await page.clock.runFor(5_001);
    await expect.poll(() => auth.calls.refresh).toBe(1);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    expect(backend.calls).toBe(2);
    expect(backend.bearerCorrect).toBe(true);
    stale.open();
    expect(await page.locator(".top-bar-ledger").count()).toBe(1);
  } finally {
    stale.open();
  }
});

for (const outcome of ["usable", "expired", "lost"])
  test(`SDK refresh failure presentation is conditional (${outcome})`, async ({
    page,
    context,
  }) => {
    await page.clock.install();
    const auth = await provider(context, {
      ...actor,
      expiresAt: Math.floor(Date.now() / 1000) + 180,
    });
    const backend = await mockMe(context, auth);
    await page.goto("/login");
    await login(page);
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    const shell = await page.locator(".top-bar-ledger").elementHandle();
    auth.refreshStatus = outcome === "lost" ? 400 : 503;
    await page.clock.runFor(90_001);
    await expect.poll(() => auth.calls.refresh > 0).toBe(true);
    if (outcome === "expired") {
      await page.clock.runFor(100_000);
      await expect(page.getByRole("main").getByRole("alert")).toHaveText(
        "Sign-in isn’t available right now. Try again in a moment.",
      );
      expect(await page.locator(".top-bar-ledger").count()).toBe(0);
      auth.refreshStatus = 200;
      auth.who = { ...actor, expiresAt: Math.floor(Date.now() / 1000) + 3600 };
      await page.clock.runFor(30_000);
      await expect(page.getByRole("button", { name: "Retry" })).toBeEnabled();
      await page.getByRole("button", { name: "Retry" }).click();
      await expect(page.locator(".top-bar-ledger")).toBeVisible();
      expect(auth.calls.login).toBe(1);
    } else if (outcome === "lost") {
      // The pinned SDK preserves a rejected proactive refresh while access is
      // still usable. Expiry plus a nonretryable rejection establishes loss.
      await page.clock.runFor(100_000);
      await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
      await page.reload();
      await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
      expect(await page.locator(".top-bar-ledger").count()).toBe(0);
      expect(backend.calls).toBe(1);
    } else {
      await expect(page.locator(".top-bar-ledger")).toBeVisible();
      expect(await shell!.evaluate((element) => element.isConnected)).toBe(true);
      expect(backend.calls).toBe(1);
    }
  });

test("pagehide/pageshow uses fresh restoration ownership and closed root cannot publish", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.locator(".top-bar-ledger")).toBeVisible();
  const restoration = gate();
  backend.gate = restoration;
  try {
    await page.evaluate(() => {
      window.dispatchEvent(new PageTransitionEvent("pagehide"));
      window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    });
    await expect.poll(() => backend.calls).toBe(2);
    expect(await page.locator(".top-bar-ledger").count()).toBe(0);
    restoration.open();
    await expect(page.locator(".top-bar-ledger")).toBeVisible();
    const other = await context.newPage();
    const disposed = gate();
    backend.gate = disposed;
    try {
      await other.goto("/");
      await expect.poll(() => backend.calls).toBe(3);
      await other.close();
      disposed.open();
      await expect(page.locator(".top-bar-ledger")).toBeVisible();
      expect(backend.calls).toBe(3);
    } finally {
      disposed.open();
      if (!other.isClosed()) await other.close();
    }
  } finally {
    restoration.open();
  }
});
