import type { BrowserContext, Page } from "@playwright/test";
import {
  actor,
  expect,
  gate,
  login,
  me,
  mockMe,
  observeErrors,
  provider,
  signOutFromAccount,
  test,
} from "./auth-support";
import { categories, methods, saved } from "./transaction-support";
import { reportGold } from "./report-support";
import { proposalFixture, receiptId } from "./proposal-support";

type Options = {
  empty?: boolean;
  viewer?: boolean;
  huge?: boolean;
  fail?: string;
  loading?: ReturnType<typeof gate>;
};
async function startToday(page: Page, context: BrowserContext, options: Options = {}) {
  const auth = await provider(context);
  await mockMe(context, auth);
  if (options.viewer)
    await context.route("**/api/v1/me", (route) =>
      route.fulfill({
        headers: { "cache-control": "no-store" },
        json: { ...me(), ledgers: me().ledgers.map((ledger) => ({ ...ledger, role: "viewer" })) },
      }),
    );
  const rows = Array.from({ length: 7 }, (_, index) =>
    saved({
      id: `00000000-0000-4000-8000-00000000020${index}`,
      merchant_display_name: `Today payment ${index}`,
      amount: options.huge ? "999999999999999.9999" : "18.0000",
    }),
  );
  const controls = {
    calls: {} as Record<string, number>,
    fail: options.fail,
    interpreting: false,
    proposalFailure: false,
    authorized: true,
    unexpected: [] as string[],
  };
  const proposal = proposalFixture();
  await context.route("**/api/v1/ledgers/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const resource = url.pathname.split("/").slice(5).join("/");
    controls.calls[resource] = (controls.calls[resource] ?? 0) + 1;
    controls.authorized &&= auth.issuedTokens.has((request.headers().authorization ?? "").slice(7));
    const headers = { "cache-control": "no-store", "retry-after": "1" };
    if (
      options.loading &&
      ["reports/monthly", "evidence/bundles", "transactions", "monthly-targets"].includes(resource)
    )
      await options.loading.waiting;
    if (controls.fail === resource || (resource === "proposals" && controls.proposalFailure)) {
      await route.fulfill({
        status: 503,
        headers,
        json: {
          error: { code: "service_unavailable", message: "Synthetic unavailable", details: {} },
        },
      });
      return;
    }
    let body: unknown;
    const month = url.searchParams.get("month")!;
    if (resource === "categories") body = { categories };
    else if (resource === "payment-methods") body = { payment_methods: methods };
    else if (resource === "reports/monthly") {
      const report = reportGold(month);
      if (options.empty) {
        report.currencies = [];
        report.transaction_count = "0";
      }
      if (options.huge)
        for (const currency of report.currencies) {
          currency.outflows = "9999999999999999999999999999999999.9999";
          currency.inflows = "0.0000";
          currency.net = "-9999999999999999999999999999999999.9999";
        }
      body = report;
    } else if (resource === "monthly-targets")
      body = {
        month,
        currency: "USD",
        target: options.empty
          ? null
          : {
              id: actor.id,
              month,
              currency: "USD",
              target_amount: options.huge ? "999999999999999.9999" : "3600.0000",
              notes: null,
              created_at: "2026-10-01T00:00:00.000000Z",
              updated_at: "2026-10-01T00:00:00.000000Z",
            },
      };
    else if (resource === "transactions")
      body = {
        transactions: options.empty
          ? []
          : rows.map((row) => {
              const { notes, allocations, items, ...summary } = row;
              void items;
              void notes;
              void allocations;
              return summary;
            }),
        next_cursor: null,
      };
    else if (resource.startsWith("transactions/"))
      body = resource.endsWith("/evidence")
        ? { items: [], next_cursor: null }
        : rows.find((row) => resource.endsWith(row.id));
    else if (resource === "evidence/bundles")
      body = {
        items: options.empty
          ? []
          : ["review_required", "queued", "interpreting", "extracting", "saved"].map(
              (status, index) => ({
                id: index ? `00000000-0000-4000-8000-00000000010${index}` : receiptId,
                title: `Today receipt ${index}`,
                status: status === "queued" && controls.interpreting ? "interpreting" : status,
                pending_proposal_id: index ? null : proposal.id,
                created_at: "2026-10-29T12:00:00Z",
                file_count: 0,
                first_file: null,
              }),
            ),
        next_cursor: null,
      };
    else if (resource === "evidence/review-count") body = { count: 1 };
    else if (resource === `evidence/bundles/${receiptId}`)
      body = {
        id: receiptId,
        title: "Today receipt 0",
        status: "review_required",
        pending_proposal_id: proposal.id,
        created_at: "2026-10-29T12:00:00Z",
        files: [],
        next_file_order: null,
      };
    else if (resource === `proposals/${proposal.id}`) body = proposal;
    else if (resource === "proposals")
      body = { ...proposal, origin: "natural_language", evidence_bundle_id: null };
    else {
      controls.unexpected.push(resource);
      await route.abort();
      return;
    }
    await route.fulfill({ headers, json: body });
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  return controls;
}

const regionReads = ["reports/monthly", "evidence/bundles", "transactions", "monthly-targets"];

test("Today loads every region once, shares rows and opens the existing receipt review", async ({
  page,
  context,
}) => {
  const errors = observeErrors(page);
  const controls = await startToday(page, context);
  const latest = page.getByRole("region", { name: "Recent payments", exact: true });
  const waiting = page.getByRole("region", { name: "Receipts in progress", exact: true });
  await expect(latest.locator(".history-row")).toHaveCount(5);
  await expect(waiting.getByRole("article")).toHaveCount(3);
  await expect(
    page
      .getByRole("region", { name: "Describe a payment" })
      .getByLabel("Quick add", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".today-instrument").getByText("Net", { exact: true })).toBeVisible();
  await expect(page.locator(".today-target").getByRole("img", { name: "$3,600.00" })).toBeVisible();
  await expect(page.getByRole("link", { name: "1 more currency in Reports →" })).toBeVisible();
  for (const resource of regionReads) expect(controls.calls[resource]).toBe(1);
  expect(controls.calls["evidence/review-count"] ?? 0).toBe(0);
  expect(controls.unexpected).toEqual([]);
  expect(controls.authorized).toBe(true);
  await page.clock.install();
  await page.clock.fastForward(120_000);
  for (const resource of regionReads) expect(controls.calls[resource]).toBe(1);
  await waiting.getByRole("link", { name: "Check it", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Review receipt" })).toBeVisible();
  expect(errors.page + errors.csp).toBe(0);
});

test("Latest opens its existing detail route and the target card reaches Targets on phone", async ({
  page,
  context,
}) => {
  await startToday(page, context);
  await page
    .getByRole("region", { name: "Recent payments", exact: true })
    .getByRole("link", { name: "Today payment 0", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Today", exact: true }).filter({ visible: true }).click();
  await page.locator(".today-target").getByRole("link", { name: "Targets", exact: true }).click();
  await expect(page.getByRole("region", { name: "Monthly targets", exact: true })).toBeVisible();
});

test("loading regions keep their own shapes and then reveal content without entrance animation", async ({
  page,
  context,
}) => {
  const loading = gate();
  try {
    await startToday(page, context, { loading });
    await expect(page.locator(".today-skeleton")).toHaveCount(4);
    await expect(page.getByLabel("Quick add", { exact: true })).toBeVisible();
    loading.open();
    await expect(page.locator(".today-skeleton")).toHaveCount(0);
    expect(
      await page
        .locator(".today-grid")
        .evaluate((element) =>
          [element, ...element.children].every(
            (region) => getComputedStyle(region).animationName === "none",
          ),
        ),
    ).toBe(true);
  } finally {
    loading.open();
  }
});

test("empty ledger explains each region with the existing action", async ({ page, context }) => {
  await startToday(page, context, { empty: true });
  await expect(page.getByText(/Nothing in USD yet this month/)).toBeVisible();
  await expect(page.getByText(/all caught up/)).toBeVisible();
  await expect(page.getByText(/No payments yet/)).toBeVisible();
  await expect(page.getByText(/^No target set for /)).toBeVisible();
  await expect(
    page.locator(".today-waiting").getByRole("link", { name: "Add a receipt" }),
  ).toBeVisible();
  await expect(
    page.locator(".today-target").getByRole("link", { name: "Set a target" }),
  ).toBeVisible();
});

test("viewer has read-only Today without capture, describe, create or set-target actions", async ({
  page,
  context,
}) => {
  await startToday(page, context, { viewer: true, empty: true });
  await expect(page.getByText(/^No target set for /)).toBeVisible();
  for (const name of ["Add a receipt", "Add a payment", "Set a target"])
    await expect(page.getByRole("link", { name, exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Quick add", { exact: true })).toHaveCount(0);
  await expect(page.locator(".today-instrument").getByText("Net", { exact: true })).toBeVisible();
});

// Cases below run in both configured viewport projects.
for (const resource of regionReads)
  test(`Today retries only the failed ${resource} region`, async ({ page, context }) => {
    const controls = await startToday(page, context, { fail: resource });
    const retry = page
      .locator(".today-workspace")
      .getByRole("button", { name: "Retry", exact: true });
    await expect(retry).toBeVisible();
    controls.fail = undefined;
    await expect(retry).toBeEnabled();
    await retry.click();
    await expect(retry).toHaveCount(0);
    for (const read of regionReads) expect(controls.calls[read]).toBe(read === resource ? 2 : 1);
  });

test("Describe a payment retains its error retry and review flow on Today", async ({
  page,
  context,
}) => {
  const controls = await startToday(page, context);
  controls.proposalFailure = true;
  await page.getByLabel("Quick add", { exact: true }).fill("paid 18 cash for lunch");
  await page.getByRole("button", { name: "Make a draft", exact: true }).click();
  await expect(
    page.getByText("Draft creation is temporarily unavailable. Try again after the pause."),
  ).toBeVisible();
  controls.proposalFailure = false;
  await page.getByRole("button", { name: "Make a draft", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Review transaction" })).toBeVisible();
});

for (const reducedMotion of ["reduce", "no-preference"] as const)
  test(`34-digit amounts wrap at 320px, tracks honor ${reducedMotion}`, async ({
    page,
    context,
  }) => {
    await page.emulateMedia({ reducedMotion });
    await page.addInitScript(() => {
      const original = Element.prototype.animate;
      const tracks: { from: string; to: string; duration: number }[] = [];
      Object.assign(window, { f2Tracks: tracks });
      Element.prototype.animate = function (frames, options) {
        if (this.classList.contains("receipt-track-fill") && Array.isArray(frames))
          tracks.push({
            from: String(frames[0].transform),
            to: String(frames[1].transform),
            duration: Number((options as KeyframeAnimationOptions).duration),
          });
        return original.call(this, frames, options);
      };
    });
    const controls = await startToday(page, context, { huge: true });
    await expect(page.locator(".today-target .rolling-money")).toBeVisible();
    for (const width of [1440, 390, 320]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(
        page.locator(".today-instrument").getByText("Net", { exact: true }),
      ).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      expect(
        await page.locator(".today-workspace .rolling-money").evaluateAll((elements) =>
          elements.every((element) => {
            const box = element.getBoundingClientRect();
            return box.left >= 0 && box.right <= innerWidth;
          }),
        ),
      ).toBe(true);
    }
    expect(
      await page
        .locator(".today-latest .ui-list-trailing")
        .evaluateAll((elements) =>
          elements.every((element) => element.scrollWidth <= element.clientWidth),
        ),
    ).toBe(true);
    controls.interpreting = true;
    await page.getByRole("link", { name: "See all", exact: true }).click();
    await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
    await page.getByRole("link", { name: "Today", exact: true }).filter({ visible: true }).click();
    await expect(page.locator('.today-receipt .receipt-track[data-stage="2"]')).toHaveCount(2);
    const tracks = await page.evaluate(
      () =>
        (window as unknown as { f2Tracks: { from: string; to: string; duration: number }[] })
          .f2Tracks,
    );
    if (reducedMotion === "reduce") expect(tracks).toHaveLength(0);
    else {
      expect(tracks).toHaveLength(1);
      expect(tracks[0]).toMatchObject({ from: `scaleX(${1 / 3})`, to: `scaleX(${2 / 3})` });
      expect(tracks[0].duration).toBeGreaterThan(0);
    }
  });

test("ledger picker remains reachable and signing out purges Today", async ({ page, context }) => {
  await startToday(page, context);
  // Top left goes home once a ledger is open; switching lives in the Account menu.
  await expect(page.locator(".top-bar-ledger")).toHaveAttribute("href", "/");
  await page.getByRole("button", { name: "Account", exact: true }).click();
  await page.getByRole("link", { name: "Choose ledger", exact: true }).click();
  await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Today", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  await signOutFromAccount(page);
  await expect(page.locator(".today-workspace")).toHaveCount(0);
  await expect(page.getByLabel("Email", { exact: true })).toBeVisible();
});

for (const width of [1440, 390, 320]) {
  for (const reducedMotion of ["no-preference", "reduce"] as const) {
    test(`polish: Today heading clears the top bar at ${width}px (${reducedMotion})`, async ({
      page,
      context,
    }) => {
      await page.setViewportSize({
        width,
        height: width === 1440 ? 900 : width === 390 ? 844 : 640,
      });
      await page.emulateMedia({ reducedMotion });
      await startToday(page, context);
      await expect(page.locator(".today-skeleton")).toHaveCount(0);
      // Do not reset scroll: this must catch the authentication focus moving the page.
      await expect
        .poll(() =>
          page.evaluate(() => {
            const topBar = document.querySelector(".top-bar")!.getBoundingClientRect();
            const boxes = [".today-heading", ".today-heading h1", ".today-heading time"].map(
              (selector) => document.querySelector(selector)!.getBoundingClientRect(),
            );
            // Desktop places the bar as a full-height sidebar; phones keep it on top.
            return topBar.height > window.innerHeight / 2
              ? Math.min(...boxes.map((box) => box.left)) - topBar.right
              : Math.min(...boxes.map((box) => box.top)) - topBar.bottom;
          }),
        )
        .toBeGreaterThanOrEqual(0);
      await expect(page.getByRole("textbox", { name: "Quick add", exact: true })).toHaveAttribute(
        "aria-labelledby",
        "today-describe-heading",
      );
      await expect(page.getByRole("button", { name: "Make a draft", exact: true })).toBeEnabled();
      // Flat surfaces: no shadows; panels carry a single hairline.
      const surfaces = await page
        .locator(".instrument, .today-panel, .today-latest .history-day > ul")
        .evaluateAll((elements) =>
          elements.map((element) => ({
            shadow: getComputedStyle(element).boxShadow,
            border: getComputedStyle(element).borderTopWidth,
            panel: element.classList.contains("today-panel"),
          })),
        );
      for (const { panel, ...surface } of surfaces)
        expect(surface).toEqual({ shadow: "none", border: panel ? "1px" : "0px" });
      const textarea = await page.locator(".today-composer textarea").evaluate((element) => ({
        fill: getComputedStyle(element).backgroundColor,
        card: getComputedStyle(element.closest(".today-panel")!).backgroundColor,
        border: getComputedStyle(element).borderTopWidth,
      }));
      expect(textarea.fill).toBe(textarea.card);
      expect(textarea.border).toBe("1px");
    });
  }
  test(`polish: Today and Receipts quiet actions align with their text at ${width}px`, async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await startToday(page, context, { empty: true });
    await expect(page.locator(".today-skeleton")).toHaveCount(0);
    const offsets = await page.locator(".today-empty:has(a)").evaluateAll((states) =>
      states.map((state) => {
        const action = state.querySelector("a")!;
        const range = document.createRange();
        range.selectNodeContents(action);
        return (
          range.getBoundingClientRect().left -
          state.querySelector("p")!.getBoundingClientRect().left
        );
      }),
    );
    expect(offsets).toHaveLength(4);
    for (const offset of offsets) expect(Math.abs(offset)).toBeLessThanOrEqual(1);
    await page
      .locator(".desktop-navigation, .mobile-navigation")
      .getByRole("link", { name: "Receipts", exact: true })
      .filter({ visible: true })
      .click();
    await expect(page.getByRole("heading", { name: "Receipts", exact: true })).toBeVisible();
    // Refresh shares the heading's row, at its trailing edge.
    const refresh = page.getByRole("button", { name: "Refresh", exact: true });
    const placement = await refresh.evaluate((button) => {
      const action = button.getBoundingClientRect();
      const heading = document.getElementById("receipts-heading")!.getBoundingClientRect();
      const middle = action.top + action.height / 2;
      return {
        sameRow: middle > heading.top && middle < heading.bottom,
        after: action.left > heading.right,
      };
    });
    expect(placement).toEqual({ sameRow: true, after: true });
  });
}
