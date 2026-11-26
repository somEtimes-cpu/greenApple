import {
  test,
  expect,
  actor,
  login,
  mockMe,
  provider,
  PASSWORD,
  type MfaFixture,
} from "./auth-support";

import { mockReferences } from "./transaction-support";

test.beforeEach(async ({ context }) => {
  await mockReferences(context);
  await context.route("**/api/v1/me/mfa", (route) => route.fulfill({ status: 204 }));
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
      return route.fulfill({ json });
    },
  );
});

const factor: MfaFixture = {
  id: "00000000-0000-4000-8000-000000000101",
  friendly_name: "Authenticator app",
  factor_type: "totp",
  status: "verified",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

test("MFA challenge gates all ledger bootstrap and supports invalid-code recovery", async ({
  context,
  page,
}) => {
  const auth = await provider(context, { ...actor, factors: [factor] });
  const backend = await mockMe(context, auth);
  let policyWrites = 0;
  await context.route("**/api/v1/me/mfa", (route) => {
    policyWrites += 1;
    return route.fulfill(
      policyWrites === 1
        ? { status: 404, json: { error: { code: "not_found", message: "synthetic", details: {} } } }
        : { status: 204 },
    );
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("form", { name: "Verify authenticator" })).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Authenticator code", exact: true }),
  ).toBeEditable();
  expect(backend.calls).toBe(0);
  auth.mfa.verifyStatus = 422;
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("123456");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText(
    "That code didn’t work. Enter a fresh one from your authenticator app.",
  );
  expect(auth.mfa.verify).toBe(1);
  await expect(
    page.getByRole("textbox", { name: "Authenticator code", exact: true }),
  ).toBeEditable();
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeEnabled();
  expect(backend.calls).toBe(0);
  auth.mfa.verifyStatus = 200;
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("234567");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect.poll(() => backend.calls).toBe(2);
  await expect.poll(() => policyWrites).toBe(3);
});

test("security sheet enrolls and removes an authenticator through fresh verification", async ({
  context,
  page,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("button", { name: "Account", exact: true })).toBeVisible();
  await page.goto("/?ledgers");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await page.getByRole("button", { name: "Security", exact: true }).click();
  await page.getByRole("button", { name: "Add authenticator" }).click();
  await expect.poll(() => auth.mfa.enroll).toBe(1);
  await expect(page.getByRole("img", { name: "Authenticator setup QR code" })).toBeVisible();
  expect(
    await page
      .getByRole("textbox", { name: "Manual setup key", exact: true })
      .inputValue()
      .then((value) => value === "synthetic-setup-private-sentinel"),
  ).toBe(true);
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("123456");
  await page.getByRole("button", { name: "Verify authenticator", exact: true }).click();
  await expect(
    page.getByText("Two-factor authentication is enabled.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Remove Authenticator app" }).click();
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("234567");
  await page.getByRole("button", { name: "Verify and remove" }).click();
  await expect(
    page.getByText("Two-factor authentication is not enabled.", { exact: true }),
  ).toBeVisible();
  expect(auth.mfa.challenge).toBe(2);
  expect(auth.mfa.remove).toBe(1);
  await page.getByRole("button", { name: "Close dialog" }).click();
  expect(
    await page
      .locator("body")
      .evaluate((body) => !body.innerHTML.includes("synthetic-setup-private-sentinel")),
  ).toBe(true);
});

test("ledger deletion confirms exact name, explains errors, reauthenticates and signs out", async ({
  context,
  page,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  let writes = 0;
  let confirmed = false;
  await context.route(`**/api/v1/ledgers/${actor.ledgerId}`, async (route) => {
    writes += 1;
    confirmed =
      route.request().method() === "DELETE" &&
      route.request().postDataJSON().confirmation === actor.ledgerName &&
      auth.calls.login >= 2;
    await route.fulfill(
      writes === 1
        ? {
            status: 401,
            json: { error: { code: "recent_auth_required", message: "synthetic", details: {} } },
          }
        : { status: 204 },
    );
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("button", { name: "Account", exact: true })).toBeVisible();
  await page.goto("/?ledgers");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await page.getByRole("button", { name: "Data & account" }).click();
  await expect(page.getByRole("button", { name: "Export", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export", exact: true })).toHaveCount(1);
  await page.getByRole("button", { name: "Export", exact: true }).click();
  const exportDialog = page.getByRole("dialog", { name: "Export transactions", exact: true });
  await expect(exportDialog).toBeVisible();
  await exportDialog.getByRole("button", { name: "Close dialog" }).click();
  await page.getByRole("button", { name: "Delete ledger", exact: true }).click();
  await page
    .getByRole("textbox", { name: `Type ${actor.ledgerName} to confirm`, exact: true })
    .fill("incorrect");
  await page.getByLabel(/Current password/).fill(PASSWORD);
  await expect(page.getByRole("button", { name: "Confirm delete ledger" })).toBeDisabled();
  await page
    .getByRole("textbox", { name: `Type ${actor.ledgerName} to confirm`, exact: true })
    .fill(actor.ledgerName);
  await page.getByRole("button", { name: "Confirm delete ledger" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "verification expired" })).toBeVisible();
  await expect(page.getByLabel(/Current password/)).toBeEmpty();
  await page.getByLabel(/Current password/).fill(PASSWORD);
  const before = backend.calls;
  await page.getByRole("button", { name: "Confirm delete ledger" }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  expect(confirmed).toBe(true);
  expect(writes).toBe(2);
  expect(backend.calls).toBe(before);
  expect(auth.calls.logout).toBe(1);
});

test("delete my data explains retained shared ledgers and separate provider deletion", async ({
  context,
  page,
}) => {
  const auth = await provider(context, { ...actor, factors: [{ ...factor }] });
  await mockMe(context, auth);
  let writes = 0;
  await context.route("**/api/v1/me", async (route) => {
    if (route.request().method() !== "DELETE") return route.fallback();
    writes += 1;
    const matches = route.request().postDataJSON().confirmation === "DELETE MY DATA";
    expect(matches).toBe(true);
    await route.fulfill({ status: 204 });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("123456");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect(page.getByRole("button", { name: "Account", exact: true })).toBeVisible();
  await page.goto("/?ledgers");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await page.getByRole("button", { name: "Data & account" }).click();
  await page.getByRole("button", { name: "Delete my data", exact: true }).click();
  const form = page.getByRole("form", { name: "Delete my data" });
  await expect(form).toContainText("Shared ledger records remain");
  await expect(form).toContainText("Supabase sign-in account remains");
  await page
    .getByRole("textbox", { name: "Type DELETE MY DATA to confirm", exact: true })
    .fill("DELETE MY DATA");
  await page.getByLabel(/Current password/).fill(PASSWORD);
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("234567");
  await page.getByRole("button", { name: "Confirm delete my data" }).click();
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible();
  expect(writes).toBe(1);
  expect(auth.mfa.verify).toBe(2);
  expect(auth.calls.login).toBe(2);
});
