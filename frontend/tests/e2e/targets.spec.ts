import type { BrowserContext, Page } from "@playwright/test";
import { actor, expect, gate, login, me, mockMe, observeErrors, provider, test } from "./auth-support";
import { enterPurchase, financialResources, financialValuesAbsentFromPersistence } from "./transaction-support";
import { reportResources } from "./report-support";
import { targetResources } from "./target-support";

async function startTargets(page: Page, context: BrowserContext, viewer = false) {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  await reportResources(context, auth.issuedTokens);
  const targets = await targetResources(context, auth.issuedTokens);
  if (viewer) await context.route("**/api/v1/me", (route) => route.fulfill({ headers: { "cache-control": "no-store" }, json: { ...me(), ledgers: me().ledgers.map((ledger) => ({ ...ledger, role: "viewer" })) } }));
  await page.goto("/login"); await login(page);
  await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await page.getByRole("link", { name: "Targets", exact: true }).click();
  const view = page.getByRole("region", { name: "Monthly reference targets", exact: true });
  const selection = view.getByRole("form", { name: "Target selection" });
  await expect(view.getByRole("region", { name: "Saved reference", exact: true })).toBeVisible();
  await selection.getByLabel("Month", { exact: true }).fill("2026-09");
  await selection.getByLabel("Currency", { exact: true }).fill("USD");
  await selection.getByRole("button", { name: "Apply selection", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Selected: 2026-09 · USD.");
  await expect(view.getByRole("region", { name: "Saved reference", exact: true })).toBeVisible();
  return { auth, targets, view, selection };
}

test("reference set edit clear keeps zero and absence distinct", async ({ page, context }) => {
  const { auth, targets, view } = await startTargets(page, context);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  const saved = view.getByRole("region", { name: "Saved reference", exact: true });
  await expect(saved.getByText("No reference set", { exact: true })).toBeVisible();
  await view.getByLabel("Reference amount", { exact: true }).fill("0");
  await view.getByRole("button", { name: "Set reference", exact: true }).click();
  await expect(saved.getByText("USD 0.0000", { exact: true })).toBeVisible();
  await expect(saved.getByText("No reference set", { exact: true })).toHaveCount(0);
  await view.getByLabel("Reference amount", { exact: true }).fill("400.1250");
  await view.getByLabel("Note (optional)", { exact: true }).fill("<b>Fictional reference note</b>");
  await view.getByRole("button", { name: "Save changes", exact: true }).click();
  await expect(saved.getByText("USD 400.1250", { exact: true })).toBeVisible();
  await expect(saved.getByText("<b>Fictional reference note</b>", { exact: true })).toBeVisible();
  expect(await saved.locator("b").count()).toBe(0);
  const clear = view.getByRole("button", { name: "Clear reference", exact: true });
  await clear.click();
  const dialog = page.getByRole("dialog", { name: "Clear this reference?", exact: true });
  await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
  await expect(dialog).toContainText("Your transactions stay unchanged.");
  await page.keyboard.press("Escape"); await expect(clear).toBeFocused(); expect(targets.writes).toEqual(["POST", "PATCH"]);
  await clear.click(); await dialog.getByRole("button", { name: "Clear reference", exact: true }).click();
  await expect(saved.getByText("No reference set", { exact: true })).toBeVisible();
  await expect(view.getByLabel("Reference amount", { exact: true })).toHaveValue("");
  await expect(view.getByRole("heading", { level: 1 })).toBeFocused();
  expect(targets.writes).toEqual(["POST", "PATCH", "DELETE"]);
  expect(targets.bearerCorrect && targets.cookies === 0 && targets.fixedRequest).toBe(true);
  expect(errors.page + errors.csp === 0 && !errors.sensitive).toBe(true);
  await financialValuesAbsentFromPersistence(page, ["2026-09", "400.1250", "Fictional reference note"]);
});
test("dirty selection and navigation retain only same-scope draft", async ({ page, context }) => {
  const { targets, view, selection } = await startTargets(page, context);
  await page.getByRole("link", { name: "Transactions", exact: true }).click();
  await page.getByRole("link", { name: "New transaction", exact: true }).click();
  await enterPurchase(page, "5.0000");
  await page.getByRole("link", { name: "Targets", exact: true }).click();
  await expect(view.getByRole("form", { name: "Reference editor" })).toBeVisible();
  await view.getByLabel("Reference amount", { exact: true }).fill("12");
  await view.getByLabel("Note (optional)", { exact: true }).fill("Fictional retained target");
  await page.getByRole("link", { name: "Reports", exact: true }).click();
  await page.getByRole("link", { name: "Targets", exact: true }).click();
  await view.getByRole("button", { name: "Resume target draft", exact: true }).click();
  await expect(view.getByLabel("Reference amount", { exact: true })).toHaveValue("12");
  await selection.getByLabel("Month", { exact: true }).fill("2026-10");
  await selection.getByRole("button", { name: "Apply selection", exact: true }).click();
  await page.getByRole("button", { name: "Keep editing", exact: true }).click();
  await expect(view.getByLabel("Reference amount", { exact: true })).toHaveValue("12");
  await selection.getByRole("button", { name: "Apply selection", exact: true }).click();
  await page.getByRole("button", { name: "Discard target draft and change selection", exact: true }).click();
  await expect(view.getByRole("status")).toContainText("Selected: 2026-10 · USD.");
  await expect(view.getByLabel("Reference amount", { exact: true })).toHaveValue("");
  await page.getByRole("link", { name: "Resume draft", exact: true }).click();
  await expect(page.getByLabel("Amount (required)", { exact: true })).toHaveValue("5.0000");
  expect(targets.writes).toHaveLength(0);
});
test("uncertain writes require explicit readback and reviewed new action", async ({ page, context }) => {
  const { targets, view } = await startTargets(page, context);
  targets.queue.push({ abort: true });
  await view.getByLabel("Reference amount", { exact: true }).fill("1");
  await view.getByRole("button", { name: "Set reference", exact: true }).click();
  await expect(view.getByRole("alert")).toContainText("outcome is unknown");
  await expect(view.getByLabel("Reference amount", { exact: true })).toBeDisabled();
  await expect(view.getByRole("button", { name: "Review and resume target draft", exact: true })).toBeDisabled();
  await view.getByRole("button", { name: "Check saved reference", exact: true }).click();
  await expect(view.getByRole("region", { name: "Saved reference", exact: true })).toContainText("USD 1.0000");
  expect(targets.writes).toEqual(["POST"]);
  await view.getByRole("button", { name: "Review and resume target draft", exact: true }).click();
  await page.getByRole("button", { name: "Use reviewed reference", exact: true }).click();
  expect(targets.writes).toEqual(["POST"]);
  await view.getByLabel("Reference amount", { exact: true }).fill("2");
  await view.getByRole("button", { name: "Save changes", exact: true }).click();
  await expect(view.getByRole("region", { name: "Saved reference", exact: true })).toContainText("USD 2.0000");
  expect(targets.writes).toEqual(["POST", "PATCH"]);
});
test("logout and late denial hide target data; viewer has no mutations", async ({ page, context }) => {
  const { targets, view } = await startTargets(page, context, true);
  await expect(view.getByText(/Read-only membership/)).toBeVisible();
  await expect(view.getByRole("form", { name: "Reference editor" })).toHaveCount(0);
  const pending = gate(); targets.queue.push({ status: 403, code: "insufficient_ledger_role", wait: pending.waiting });
  const reads = targets.reads;
  try {
    await view.getByRole("button", { name: "Refresh reference", exact: true }).click();
    await expect.poll(() => targets.reads).toBe(reads + 1);
    await page.getByRole("button", { name: "Sign out", exact: true }).click();
    await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
    pending.open();
    await expect(view).toHaveCount(0); expect(targets.writes).toHaveLength(0);
  } finally { pending.open(); }
});
test("targets remain responsive and keyboard operable with fresh route nonces", async ({ page, context }) => {
  const { view } = await startTargets(page, context);
  await view.getByRole("button", { name: "Set reference", exact: true }).click();
  await expect(view.getByRole("alert", { name: "Review reference", exact: true })).toBeFocused();
  await view.getByRole("alert", { name: "Review reference", exact: true }).getByRole("link").click();
  await expect(view.getByLabel("Reference amount", { exact: true })).toBeFocused();
  await view.getByLabel("Reference amount", { exact: true }).fill("999999999999999.9999");
  for (const width of [320, 390, 768, 1000, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const box = await view.getByRole("button", { name: "Set reference", exact: true }).boundingBox();
    expect(box !== null && box.height >= 44 && box.width >= 44).toBe(true);
  }
  const first = await page.request.get("/targets"); const second = await page.request.get("/targets");
  const nonce = (policy: string | undefined) => policy?.match(/'nonce-([^']+)'/)?.[1];
  const a = nonce(first.headers()["content-security-policy"]); const b = nonce(second.headers()["content-security-policy"]);
  expect(!!a && !!b && a !== b).toBe(true);
  expect(first.headers()["content-security-policy"].includes("unsafe-eval")).toBe(false);
});
