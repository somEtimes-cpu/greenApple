import { createServer, type Server } from "node:http";
import { actor, assertPrivateValuesAbsent, expect, gate, login, mockMe, observeErrors, PASSWORD, provider, test } from "./auth-support";

let upstream: Server;
let sink: Server;
let sinkCalls = 0;
test.beforeAll(async () => {
  sink = createServer((_request, response) => { sinkCalls += 1; response.end(); });
  await new Promise<void>((resolve) => sink.listen(0, "127.0.0.1", resolve));
  const sinkAddress = sink.address();
  if (!sinkAddress || typeof sinkAddress === "string") throw new Error("test_server_unavailable");
  upstream = createServer((request, response) => {
    if (request.url === "/api/v1/_test/redirect") { response.writeHead(302, { location: `http://127.0.0.1:${sinkAddress.port}/sink` }); response.end(); }
    else { response.writeHead(401, { "cache-control": "no-store", "www-authenticate": "Bearer", "content-type": "application/json" }); response.end(JSON.stringify({ error: { code: "authentication_required", message: "Authentication required", details: {} } })); }
  });
  await new Promise<void>((resolve) => upstream.listen(8103, "127.0.0.1", resolve));
});
test.afterAll(async () => {
  await Promise.all([upstream, sink].map((server) => new Promise<void>((resolve) => { server.closeAllConnections(); server.close(() => resolve()); })));
});

test("SDK login waits for me, renders shell, and clears before logout completes", async ({ page, context }) => {
  const errors = observeErrors(page);
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const bootstrap = gate(); backend.gate = bootstrap;
  const cleanup = gate(); auth.logoutGate = cleanup;
  try {
    await page.goto("/login"); await login(page);
    await expect.poll(() => backend.calls).toBe(1);
    await expect(page.getByRole("status")).toHaveText("Connecting securely…");
    expect(new URL(page.url()).pathname).toBe("/login");
    expect(await page.getByRole("list", { name: "Ledgers" }).count()).toBe(0);
    bootstrap.open();
    await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
    await expect(page).toHaveURL("/");
    expect(auth.calls.login).toBe(1); expect(auth.calls.passwordCorrect).toBe(true);
    expect(backend.bearerCorrect).toBe(true); expect(backend.cookies + auth.calls.cookies + auth.calls.unexpected).toBe(0);
    await assertPrivateValuesAbsent(page, [PASSWORD, auth.token]);
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect.poll(() => auth.calls.logout).toBe(1);
    expect(await page.getByRole("list", { name: "Ledgers" }).count()).toBe(0);
    await expect(page).toHaveURL("/login");
    await assertPrivateValuesAbsent(page, [actor.displayName, actor.ledgerName, PASSWORD, auth.token]);
    cleanup.open();
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    expect(errors.page + errors.csp).toBe(0); expect(errors.sensitive).toBe(false);
  } finally { bootstrap.open(); cleanup.open(); }
});

test("actual rewrite retains challenge/status/no-store and does not follow an upstream redirect", async ({ request }) => {
  const response = await request.get("/api/v1/_test/challenge");
  expect(response.status()).toBe(401);
  expect(response.headers()["www-authenticate"] === "Bearer" && response.headers()["cache-control"] === "no-store").toBe(true);
  const before = sinkCalls;
  // Transport-only probe, not authentication proof: no real credential here.
  const redirect = await request.get("/api/v1/_test/redirect", { headers: { Authorization: "Bearer synthetic-transport-test" }, maxRedirects: 0 });
  expect(redirect.status()).toBe(302); expect(sinkCalls).toBe(before);
});
