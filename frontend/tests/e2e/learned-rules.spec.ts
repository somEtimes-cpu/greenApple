import type { BrowserContext, Page } from "@playwright/test";
import { expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { financialResources, financialValuesAbsentFromPersistence } from "./transaction-support";
import { categoryId, mapping, merchantId, newRuleId, profile, rule } from "../learned-fixtures";

async function learnedResources(
  context: BrowserContext,
  auth: Awaited<ReturnType<typeof provider>>,
) {
  const state = {
    rules: [rule()],
    mappings: [mapping()],
    writes: [] as { method: string; path: string }[],
    bearerCorrect: true,
  };
  await context.route(
    /\/api\/v1\/ledgers\/[^/]+\/(?:category-preferences|merchant-item-mappings|merchants)(?:[/?]|$)/,
    async (route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const method = request.method();
      const bearer = request.headers().authorization ?? "";
      state.bearerCorrect &&=
        bearer.startsWith("Bearer ") &&
        auth.issuedTokens.has(bearer.slice(7)) &&
        !request.headers().cookie;
      if (method !== "GET") state.writes.push({ method, path });
      if (method === "DELETE") {
        state.rules = state.rules.filter((row) => !path.endsWith(row.id));
        state.mappings = state.mappings.filter((row) => !path.endsWith(row.id));
        await route.fulfill({ status: 204, headers: { "cache-control": "no-store" } });
        return;
      }
      let json: unknown;
      if (method === "POST" || method === "PATCH") {
        const input = request.postDataJSON() as {
          concept_key: string;
          preferred_category_id: string;
        };
        const saved = rule({
          id: method === "POST" ? newRuleId : path.split("/").at(-1),
          source: "user",
          confidence: "1.0000",
          ...input,
        });
        state.rules = [...state.rules.filter((row) => row.id !== saved.id), saved];
        json = saved;
      } else if (path.endsWith("category-preferences"))
        json = { preferences: state.rules, next_after: null };
      else if (path.endsWith("merchant-item-mappings"))
        json = { items: state.mappings, next_cursor: null };
      else if (path.endsWith("category-profile")) json = profile();
      else
        json = {
          items: [{ id: merchantId, name: "Synthetic pharmacy", transaction_count: 3 }],
          next_cursor: null,
        };
      await route.fulfill({
        status: method === "POST" ? 201 : 200,
        json,
        headers: { "cache-control": "no-store" },
      });
    },
  );
  return state;
}
async function start(page: Page, context: BrowserContext) {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const state = await learnedResources(context, auth);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  // Learned sits under "More" in the desktop sidebar and in the Account menu on phones.
  const sidebar = page.locator(".desktop-navigation");
  if (await sidebar.isVisible()) {
    await sidebar.locator(".navigation-more summary").click();
    await sidebar.getByRole("link", { name: "Learned", exact: true }).click();
  } else {
    await page.getByRole("button", { name: "Account", exact: true }).click();
    await page.locator(".account-menu").getByRole("link", { name: "Learned", exact: true }).click();
  }
  await expect(page.getByRole("heading", { name: "Learned from you", exact: true })).toBeVisible();
  return { state, errors };
}

test("view, add and edit user rule, confirm learned rule deletion and mapping deletion", async ({
  page,
  context,
}) => {
  const { state, errors } = await start(page, context);
  const rules = page.getByRole("region", { name: "Rules", exact: true });
  const mappings = page.getByRole("region", { name: "Receipt items", exact: true });
  await expect(rules.getByText("skincare", { exact: true })).toBeVisible();
  await expect(rules.getByText("Learned", { exact: true })).toBeVisible();
  await expect(mappings.getByRole("heading", { name: "Synthetic pharmacy" })).toBeVisible();
  await expect(mappings.getByText("Face cream", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /^Synthetic pharmacy/ }).click();
  await expect(page.getByText("66.666667%", { exact: true })).toBeVisible();
  await rules.getByRole("button", { name: "Add rule", exact: true }).click();
  const editor = page.getByRole("dialog", { name: "Add rule", exact: true });
  await expect(editor.getByRole("button", { name: "Close dialog" })).toBeFocused();
  await editor.getByRole("textbox", { name: "Concept", exact: true }).fill("coffee");
  await editor.getByRole("combobox", { name: "Category", exact: true }).selectOption(categoryId);
  await editor.getByRole("button", { name: "Save rule", exact: true }).click();
  await expect(editor).not.toBeVisible();
  await expect(rules.getByText("coffee", { exact: true })).toBeVisible();
  await expect(rules.getByText("User", { exact: true })).toBeVisible();
  await rules.getByRole("button", { name: "Edit category for coffee" }).click();
  const edit = page.getByRole("dialog", { name: "Edit category", exact: true });
  await edit
    .getByRole("combobox", { name: "Category", exact: true })
    .selectOption({ label: "Unclassified" });
  await edit.getByRole("button", { name: "Save rule", exact: true }).click();
  await expect(edit).not.toBeVisible();
  for (const kind of ["rule", "mapping"] as const) {
    const open = page.getByRole("button", {
      name:
        kind === "rule"
          ? "Delete rule for skincare"
          : "Delete mapping for Face cream at Synthetic pharmacy",
    });
    await open.click();
    const confirmation = page.getByRole("dialog", { name: `Delete ${kind}?`, exact: true });
    await expect(confirmation.getByText(/Past transactions are not changed/)).toBeVisible();
    await confirmation.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(open).toBeFocused();
    expect(state.writes.filter((write) => write.method === "DELETE")).toHaveLength(
      kind === "rule" ? 0 : 1,
    );
    await open.click();
    await confirmation.getByRole("button", { name: `Delete ${kind}`, exact: true }).click();
    await expect(confirmation).not.toBeVisible();
    await expect(
      page.getByRole("heading", { name: kind === "rule" ? "Rules" : "Receipt items", exact: true }),
    ).toBeFocused();
  }
  await expect(rules.getByText("skincare", { exact: true })).toHaveCount(0);
  await expect(mappings.getByText("Face cream", { exact: true })).toHaveCount(0);
  expect(state.writes.map((write) => write.method)).toEqual(["POST", "PATCH", "DELETE", "DELETE"]);
  expect(state.bearerCorrect && errors.page === 0 && errors.csp === 0 && !errors.sensitive).toBe(
    true,
  );
  await financialValuesAbsentFromPersistence(page, ["skincare", "coffee", "Face cream"]);
});

test("keyboard cancellation, reduced motion and mobile/desktop layout", async ({
  page,
  context,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await start(page, context);
  const open = page.getByRole("button", { name: "Add rule", exact: true });
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Add rule", exact: true });
  await expect(dialog.getByRole("button", { name: "Close dialog" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await expect
    .poll(() => dialog.evaluate((element) => element.contains(document.activeElement)))
    .toBe(true);
  await page.keyboard.press("Escape");
  await expect(open).toBeFocused();
  for (const width of [320, 390, 1024, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    const box = await open.boundingBox();
    expect(box !== null && box.width >= 44 && box.height >= 44).toBe(true);
    if (width < 1024) await expect(page.locator(".tab-bar a")).toHaveCount(4);
  }
  const responses = [await page.request.get("/learned"), await page.request.get("/learned")];
  const nonces = responses.map(
    (response) => response.headers()["content-security-policy"].match(/'nonce-([^']+)'/)?.[1],
  );
  expect(responses.every((response) => response.status() === 200)).toBe(true);
  expect(nonces[0]).toBeTruthy();
  expect(nonces[0]).not.toBe(nonces[1]);
});
