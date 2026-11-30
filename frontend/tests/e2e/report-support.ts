import type { BrowserContext, Page } from "@playwright/test";
import { rangeFixtures } from "../report-range-fixtures";
import type { MonthlyReport } from "../../features/reports/contracts";
import type { Glance } from "../../features/reports/glance";

// Literal EUR/USD subset of the backend totals-and-splits gold; no browser aggregation.
export function reportGold(month: string): MonthlyReport {
  return {
    month,
    transaction_count: "9",
    currencies: [
      {
        currency: "EUR",
        transaction_count: "1",
        inflows: "0.0000",
        outflows: "2.0000",
        net: "-2.0000",
        categories: [
          {
            category_id: "00000000-0000-4000-8000-000000000011",
            name: "Renamed shared category",
            direction_scope: "both",
            is_active: false,
            is_unclassified: false,
            inflows: "0.0000",
            outflows: "2.0000",
            net: "-2.0000",
          },
        ],
      },
      {
        currency: "USD",
        transaction_count: "8",
        inflows: "1.1002",
        outflows: "0.3001",
        net: "0.8001",
        categories: [
          {
            category_id: "00000000-0000-4000-8000-000000000011",
            name: "Renamed shared category",
            direction_scope: "both",
            is_active: false,
            is_unclassified: false,
            inflows: "1.0252",
            outflows: "0.0500",
            net: "0.9752",
          },
          {
            category_id: "00000000-0000-4000-8000-000000000012",
            name: "Unclassified",
            direction_scope: "both",
            is_active: true,
            is_unclassified: true,
            inflows: "0.0000",
            outflows: "0.1501",
            net: "-0.1501",
          },
          {
            category_id: "00000000-0000-4000-8000-000000000015",
            name: "Private outflow category",
            direction_scope: "outflow",
            is_active: true,
            is_unclassified: false,
            inflows: "0.0000",
            outflows: "0.1000",
            net: "-0.1000",
          },
          {
            category_id: "00000000-0000-4000-8000-000000000016",
            name: "Private inflow category",
            direction_scope: "inflow",
            is_active: true,
            is_unclassified: false,
            inflows: "0.0750",
            outflows: "0.0000",
            net: "0.0750",
          },
        ],
      },
    ],
  };
}
export function reportZero(month: string): MonthlyReport {
  return {
    month,
    transaction_count: "1",
    currencies: [
      {
        currency: "USD",
        transaction_count: "1",
        inflows: "0.0000",
        outflows: "0.0000",
        net: "0.0000",
        categories: [],
      },
    ],
  };
}
export type ReportOutcome = {
  body?: MonthlyReport;
  status?: number;
  code?: string;
  retryAfter?: string;
  wait?: Promise<void>;
};
/** The phone Reports summary for September 2026 (Tuesday 15th). */
export function glanceGold(): Glance {
  return {
    today: "2026-09-15",
    week_from: "2026-09-14",
    week_to: "2026-09-20",
    month: "2026-09",
    month_from: "2026-09-01",
    month_to: "2026-09-30",
    previous_month: "2026-08",
    currencies: [
      {
        currency: "USD",
        today: { outflows: "0.0000", top_categories: [] },
        week: {
          outflows: "12.5001",
          top_categories: [
            {
              category_id: "00000000-0000-4000-8000-000000000012",
              name: "Unclassified",
              is_unclassified: true,
              outflows: "12.5001",
            },
          ],
        },
        month: {
          outflows: "40.1235",
          top_categories: [
            {
              category_id: "00000000-0000-4000-8000-000000000011",
              name: "Groceries",
              is_unclassified: false,
              outflows: "30.0001",
            },
            {
              category_id: "00000000-0000-4000-8000-000000000012",
              name: "Unclassified",
              is_unclassified: true,
              outflows: "10.1234",
            },
          ],
          inflows: "5.0000",
          net: "-35.1235",
          previous_outflows: "126.1235",
          change: "-86.0000",
        },
      },
      {
        currency: "EUR",
        today: { outflows: "0.0000", top_categories: [] },
        week: { outflows: "0.0000", top_categories: [] },
        month: {
          outflows: "2.0000",
          top_categories: [],
          inflows: "0.0000",
          net: "-2.0000",
          previous_outflows: "0.0000",
          change: "2.0000",
        },
      },
    ],
  };
}

/** Opens Reports from the navigation. Phones land on the short summary, so go on to the rest. */
export async function openFullReport(page: Page) {
  await page.getByRole("link", { name: "Reports", exact: true }).filter({ visible: true }).click();
  if (page.viewportSize()!.width < 1024)
    await page.getByRole("link", { name: "See full report", exact: true }).click();
}

export async function reportResources(context: BrowserContext, issuedTokens: Set<string>) {
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/reports\/glance$/, (route) =>
    route.fulfill({ headers: { "cache-control": "no-store" }, json: glanceGold() }),
  );
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/reports\/cash-flow\?/, async (route) => {
    const query = new URL(route.request().url()).searchParams;
    const body = rangeFixtures(query.get("date_from")!, query.get("date_to")!).cash;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
  const controls = {
    calls: 0,
    finished: 0,
    bearerCorrect: true,
    cookies: 0,
    fixedRequest: true,
    months: [] as string[],
    queue: [] as ReportOutcome[],
  };
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/reports\/monthly\?/, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const month = url.searchParams.get("month") ?? "";
    controls.calls += 1;
    controls.months.push(month);
    const bearer = request.headers().authorization ?? "";
    controls.bearerCorrect &&= bearer.startsWith("Bearer ") && issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    controls.fixedRequest &&=
      request.method() === "GET" &&
      request.postData() === null &&
      [...url.searchParams.keys()].join() === "month";
    const outcome = controls.queue.shift() ?? { body: reportGold(month) };
    try {
      await outcome.wait;
      await route.fulfill({
        status: outcome.status ?? 200,
        headers: { "cache-control": "no-store", "retry-after": outcome.retryAfter ?? "1" },
        json: outcome.status
          ? {
              error: { code: outcome.code, message: "report-private-server-sentinel", details: {} },
            }
          : (outcome.body ?? reportGold(month)),
      });
    } finally {
      controls.finished += 1;
    }
  });
  return controls;
}
