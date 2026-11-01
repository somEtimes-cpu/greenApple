import type { BrowserContext } from "@playwright/test";
import { rangeFixtures } from "../report-range-fixtures";
import type { MonthlyReport } from "../../features/reports/contracts";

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
export async function reportResources(context: BrowserContext, issuedTokens: Set<string>) {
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
