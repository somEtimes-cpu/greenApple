import type { BrowserContext, Page } from "@playwright/test";
import { expect, login, me, mockMe, observeErrors, provider, test } from "./auth-support";
import {
  cashId,
  fallbackId,
  financialResources,
  financialValuesAbsentFromPersistence,
  saved,
  startCapture,
} from "./transaction-support";
import { proposalFixture } from "./proposal-support";
import { ProposalViewSchema } from "../../features/proposals/contracts";

async function textEnvironment(page: Page, context: BrowserContext) {
  const e = await startCapture(page, context);
  const proposal = ProposalViewSchema.parse({
    ...proposalFixture(),
    evidence_bundle_id: null,
    origin: "natural_language",
  });
  Object.assign(proposal.candidate.transaction, {
    amount: "18.0000",
    merchant_display_name: "Panera",
    occurred_on: "2026-10-21",
    payment_method_id: cashId,
    payment_method_hint: null,
  });
  proposal.candidate.allocations[0].amount = "18.0000";
  const controls = {
    proposal,
    failure: null as "503" | "offline" | "422" | "429" | null,
    writes: [] as { path: string; body: unknown }[],
    reads: 0,
  };
  const errors = observeErrors(page, () => ["text-provider-private-sentinel"]);
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/proposals(?:\/.*)?$/, async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    expect(e.auth.issuedTokens.has((request.headers().authorization ?? "").slice(7))).toBe(true);
    expect(request.headers().cookie).toBeUndefined();
    const headers = { "cache-control": "no-store", "retry-after": "2" };
    if (request.method() === "GET") {
      controls.reads++;
      return route.fulfill({ headers, json: proposal });
    }
    controls.writes.push({
      path,
      body: request.postData() === null ? null : request.postDataJSON(),
    });
    if (path.endsWith("/proposals")) {
      const failure = controls.failure;
      controls.failure = null;
      if (failure === "offline") return route.abort("failed");
      if (failure)
        return route.fulfill({
          status: Number(failure),
          headers,
          json: {
            error: {
              code:
                failure === "429"
                  ? "rate_limited"
                  : failure === "503"
                    ? "proposal_unavailable"
                    : "validation_error",
              message: "text-provider-private-sentinel",
              details: {},
            },
          },
        });
      return route.fulfill({ status: 201, headers, json: proposal });
    }
    if (path.endsWith("/accept")) {
      const record = saved({
        ...request.postDataJSON(),
        id: "00000000-0000-4000-8000-000000000701",
      });
      e.resources.records.push(record);
      proposal.status = "accepted";
      return route.fulfill({ status: 201, headers, json: record });
    }
    expect(path.endsWith("/reject")).toBe(true);
    expect(request.postData()).toBeNull();
    proposal.status = "rejected";
    return route.fulfill({ headers, json: proposal });
  });
  async function describe(text: string) {
    await page.getByLabel("Describe it", { exact: true }).fill(text);
    await page.getByRole("button", { name: "Create draft", exact: true }).click();
  }
  return { ...e, controls, errors, describe };
}

for (const kind of ["purchase", "income"] as const) {
  test(`describe ${kind}, review without receipt and explicitly accept on phone and desktop`, async ({
    page,
    context,
  }, info) => {
    const e = await textEnvironment(page, context);
    const manual = page.locator('form[aria-label="Manual transaction"]');
    await manual.getByLabel("Merchant", { exact: true }).fill("Keep manual draft");
    if (kind === "income") {
      Object.assign(e.controls.proposal.candidate.transaction, {
        direction: "inflow",
        transaction_kind: "income",
        amount: "3200.0000",
        merchant_display_name: null,
        source_name: "Acme",
        payment_method_id: null,
      });
      e.controls.proposal.candidate.allocations[0].amount = "3200.0000";
    }
    const text =
      kind === "purchase"
        ? "paid 18 cash for lunch at Panera yesterday"
        : "salary 3200 from Acme yesterday";
    await e.describe(text);
    const dialog = page.getByRole("dialog", { name: "Review transaction", exact: true });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole("region", { name: "Receipt preview" })).toHaveCount(0);
    expect(e.controls.reads).toBe(0);
    if (info.project.name.startsWith("mobile")) {
      await dialog.getByLabel("Review size").selectOption("2");
      await page.setViewportSize({ width: 320, height: 640 });
    } else {
      const form = await dialog.locator(".proposal-editor").boundingBox();
      const body = await dialog.locator(".proposal-comparison").boundingBox();
      expect(form!.width).toBeCloseTo(body!.width, 0);
    }
    const review = dialog.getByRole("form", { name: "Proposal review" });
    await expect(review.getByLabel("Amount", { exact: true })).toHaveValue(
      // The money input displays trailing-zero decimals at two places.
      kind === "purchase" ? "18.00" : "3200.00",
    );
    await expect(review.getByLabel("Date", { exact: true })).toHaveValue("2026-10-21");
    expect(await manual.getByLabel("Merchant", { exact: true }).inputValue()).toBe(
      "Keep manual draft",
    );
    await expect(review.getByRole("button", { name: "Accept", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    await review.getByRole("button", { name: "Accept", exact: true }).click();
    await expect(page).toHaveURL(/\/transactions\/00000000-0000-4000-8000-000000000701$/);
    await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
    expect(e.controls.writes).toHaveLength(2);
    expect(e.controls.writes[0].body).toEqual({ text });
    expect(e.controls.writes[1].body).toMatchObject({
      amount: kind === "purchase" ? "18.0000" : "3200.0000",
      transaction_kind: kind,
      direction: kind === "purchase" ? "outflow" : "inflow",
      payment_method_id: kind === "purchase" ? cashId : null,
      allocations: [
        { category_id: fallbackId, amount: kind === "purchase" ? "18.0000" : "3200.0000" },
      ],
    });
    expect(e.resources.writes).toEqual([]);
    await financialValuesAbsentFromPersistence(page, [text, "Keep manual draft"]);
    expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
  });
}

test("ambiguous description remains editable, requires its missing date and preserves the manual draft after rejection", async ({
  page,
  context,
}) => {
  const e = await textEnvironment(page, context);
  Object.assign(e.controls.proposal.candidate.transaction, {
    occurred_on: null,
    payment_method_id: null,
  });
  e.controls.proposal.candidate.review_reasons = [
    "missing_date",
    "ambiguous_amount",
    "unclassified",
  ];
  const manual = page.getByRole("form", { name: "Manual transaction" });
  await manual.getByLabel("Merchant", { exact: true }).fill("Manual draft stays");
  await e.describe("lunch 18 or 20 with tip");
  const dialog = page.getByRole("dialog", { name: "Review transaction", exact: true });
  await expect(dialog).toBeVisible();
  if (page.viewportSize()!.width < 1024) await dialog.getByLabel("Review size").selectOption("2");
  await expect(dialog.getByLabel("Date", { exact: true })).toHaveValue("");
  await expect(
    dialog.getByText("More than one amount was mentioned. Check the total."),
  ).toBeVisible();
  await dialog.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(
    dialog.getByRole("alert", { name: "Review transaction", exact: true }),
  ).toBeFocused();
  expect(e.controls.writes).toHaveLength(1);
  await dialog.getByRole("button", { name: "Reject", exact: true }).click();
  const confirmation = page.getByRole("dialog", { name: "Reject proposal?", exact: true });
  await confirmation.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(e.controls.writes).toHaveLength(1);
  await dialog.getByRole("button", { name: "Reject", exact: true }).click();
  await confirmation.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(manual.getByLabel("Merchant", { exact: true })).toHaveValue("Manual draft stays");
  await expect(page.getByLabel("Describe it", { exact: true })).toHaveValue("");
  expect(e.resources.writes).toEqual([]);
});

for (const failure of ["503", "offline", "422", "429"] as const) {
  test(`${failure} retains text with sanitized explicit recovery and no automatic create retry`, async ({
    page,
    context,
  }) => {
    const e = await textEnvironment(page, context);
    e.controls.failure = failure;
    await e.describe("paid 18 cash yesterday");
    await expect(page.locator(".describe-entry .ui-notice")).toContainText(
      failure === "429"
        ? "Draft limit reached"
        : failure === "503"
          ? "temporarily unavailable"
          : failure === "422"
            ? "Check the description"
            : "Check your connection",
    );
    await expect(page.getByLabel("Describe it", { exact: true })).toHaveValue(
      "paid 18 cash yesterday",
    );
    if (failure === "503" || failure === "429")
      await expect(
        page.getByRole("button", { name: "Please wait before retrying", exact: true }),
      ).toBeDisabled();
    await expect(page.getByRole("button", { name: "Create draft", exact: true })).toBeEnabled();
    expect(e.controls.writes).toHaveLength(1);
    await page.getByRole("button", { name: "Create draft", exact: true }).click();
    await expect(
      page.getByRole("dialog", { name: "Review transaction", exact: true }),
    ).toBeVisible();
    expect(e.controls.writes).toHaveLength(2);
    expect(e.errors.sensitive).toBe(false);
  });
}

test("viewer deep link hides Describe it and makes no proposal writes", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  const resources = await financialResources(context, auth);
  await context.route("**/api/v1/me", (route) =>
    route.fulfill({
      headers: { "cache-control": "no-store" },
      json: { ...me(), ledgers: me().ledgers.map((l) => ({ ...l, role: "viewer" })) },
    }),
  );
  const proposalRequests: string[] = [];
  await context.route(/\/proposals(?:\/.*)?$/, (route) => {
    proposalRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto("/login");
  await login(page);
  await expect(page).toHaveURL("/");
  await page.goto("/transactions/new");
  await expect(page.getByText("This ledger is read-only.", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Describe it", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Create draft", exact: true })).toHaveCount(0);
  expect(proposalRequests).toEqual([]);
  expect(resources.writes).toEqual([]);
});
