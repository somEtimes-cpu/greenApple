import { act, cleanup, render } from "@testing-library/react";
import { createElement, StrictMode, useLayoutEffect } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { ApiFailure, requestApi, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import type { MeResponse } from "../../lib/me";

type Scope = import("../../features/transactions/workspace").WorkspaceScope;
type ScopeSource = import("../../features/transactions/workspace").WorkspaceScopeSource;
type Controller = ReturnType<
  typeof import("../../features/reports/controller").createMonthlyReportController
>;
type ReportContext = ReturnType<typeof import("../../features/reports/provider").useMonthlyReport>;

const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
  request: vi.fn(),
  pathname: "/reports",
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    getSnapshot: () => control.state,
    observeState: (listener: (state: AuthState) => void) => {
      control.observers.add(listener);
      listener(control.state);
      return () => {
        control.observers.delete(listener);
      };
    },
    request: control.request,
    signOut: async () => {},
  }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => control.pathname }));

const ledgerId = "00000000-0000-4000-8000-000000000001";
const userId = "00000000-0000-4000-8000-000000000101";
const categoryId = "00000000-0000-4000-8000-000000000011";
const ledger: MeResponse["ledgers"][number] = {
  id: ledgerId,
  name: "Synthetic ledger",
  role: "owner",
  base_currency: "USD",
  timezone: "America/Chicago",
};
const me: MeResponse = {
  user: { id: userId, email: null, display_name: null },
  ledgers: [ledger],
};
const disposers: (() => void)[] = [];

function payload(month = "2026-09") {
  return {
    month,
    transaction_count: "3",
    currencies: [
      {
        currency: "EUR",
        transaction_count: "1",
        inflows: "0.3000",
        outflows: "0.0000",
        net: "0.3000",
        categories: [
          {
            category_id: categoryId,
            name: "Synthetic current category",
            direction_scope: "both",
            is_active: false,
            is_unclassified: false,
            inflows: "0.3000",
            outflows: "0.0000",
            net: "0.3000",
          },
        ],
      },
      {
        currency: "USD",
        transaction_count: "2",
        inflows: "0.0000",
        outflows: "1999999999999999.9998",
        net: "-1999999999999999.9998",
        categories: [
          {
            category_id: categoryId,
            name: "Synthetic current category",
            direction_scope: "both",
            is_active: false,
            is_unclassified: false,
            inflows: "0.0000",
            outflows: "1999999999999999.9998",
            net: "-1999999999999999.9998",
          },
        ],
      },
    ],
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

function authenticatedRequest<T>(options: ApiRequest<T>): Promise<T> {
  return requestApi(options, {
    readCredential: async () => ({
      accessToken: "synthetic",
      principal: "synthetic",
      revision: 1,
      expiresAt: Date.now() + 60_000,
    }),
    reconcile: () => {},
    isCurrent: () => true,
  });
}

async function harness(timezone = ledger.timezone) {
  const { createMonthlyReportController } = await import("../../features/reports/controller");
  const selectedLedger = { ...ledger, timezone };
  const authState: AuthState = {
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [selectedLedger] },
  };
  const scopeSnapshot: Scope = {
    tag: "ready",
    epoch: 1,
    userId,
    ledgerId,
    ledger: selectedLedger,
  };
  const listeners = new Set<() => void>();
  const scope: ScopeSource = {
    getSnapshot: () => scopeSnapshot,
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    reject: () => {
      throw new Error("Unexpected synthetic scope rejection");
    },
  };
  const requests: ApiRequest<unknown>[] = [];
  const responses: ReturnType<typeof deferred<unknown>>[] = [];
  const request = async <T>(options: ApiRequest<T>): Promise<T> => {
    requests.push(options);
    const pending = responses.shift();
    if (!pending) throw new ApiFailure("contract");
    const parsed = options.schema.safeParse(await pending.promise);
    if (!parsed.success) throw new ApiFailure("contract");
    return parsed.data;
  };
  const controller = createMonthlyReportController(
    { getSnapshot: () => authState, request },
    scope,
  );
  const queue = () => {
    const pending = deferred<unknown>();
    responses.push(pending);
    return pending;
  };
  const initial = queue();
  controller.setNavigation("/reports");
  expect(requests).toHaveLength(0);
  const disconnect = controller.connect();
  disposers.push(disconnect);
  await act(async () => {});
  return { controller, requests, queue, initial };
}

async function finishInitial(current: Awaited<ReturnType<typeof harness>>) {
  await act(async () => {
    current.initial.resolve(payload());
  });
  expect(current.controller.getSnapshot().resource).toEqual({ tag: "ready", data: payload() });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-10-01T00:30:00Z"));
  control.state = { tag: "authenticated", pending: false, me };
  control.observers.clear();
  control.request.mockReset();
  control.pathname = "/reports";
});
afterEach(() => {
  cleanup();
  for (const dispose of disposers.splice(0)) dispose();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

test("test_monthly_report_api_contract", async () => {
  const { loadMonthlyReport } = await import("../../features/reports/api");
  const wire = payload();
  const fetcher = vi.fn().mockResolvedValue(Response.json(wire));
  vi.stubGlobal("fetch", fetcher);
  const signal = new AbortController().signal;
  const boundary: ApiRequest<unknown>[] = [];
  const request = <T>(options: ApiRequest<T>) => {
    boundary.push(options);
    return authenticatedRequest(options);
  };
  expect(await loadMonthlyReport(request, ledgerId, "2026-09", signal)).toEqual(wire);
  expect(boundary).toHaveLength(1);
  expect(boundary[0]).toMatchObject({
    path: `/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-09`,
    method: "GET",
    cache: "no-store",
    signal,
  });
  expect(boundary[0].json).toBeUndefined();
  expect(fetcher).toHaveBeenCalledTimes(1);
  const [path, options] = fetcher.mock.calls[0];
  expect(path).toBe(`/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-09`);
  expect(options).toMatchObject({
    method: "GET",
    cache: "no-store",
    credentials: "same-origin",
    redirect: "error",
    referrerPolicy: "no-referrer",
  });
  expect(options.body).toBeUndefined();
  expect(boundary[0].schema.safeParse({ ...wire, unexpected: true }).success).toBe(false);
});

test.each([
  ["bad", "2026-09"],
  [`${ledgerId}/reports`, "2026-09"],
  [`${ledgerId}?month=2026-08`, "2026-09"],
  [ledgerId, "2026-09&currency=USD"],
  [ledgerId, "2026-09\n"],
  [ledgerId, "0000-01"],
])(
  "report API rejects invalid runtime scope/month before transport (case %#)",
  async (id, month) => {
    const { loadMonthlyReport } = await import("../../features/reports/api");
    const request = vi.fn();
    await expect(loadMonthlyReport(request, id, month)).rejects.toMatchObject({ kind: "contract" });
    expect(request).not.toHaveBeenCalled();
  },
);

test.each([
  { name: "echo", body: payload("2026-10") },
  { name: "numeric overall count", body: { ...payload(), transaction_count: 3 } },
  {
    name: "numeric currency count",
    body: { ...payload(), currencies: [{ ...payload().currencies[0], transaction_count: 1 }] },
  },
  {
    name: "numeric money",
    body: { ...payload(), currencies: [{ ...payload().currencies[0], inflows: 0.3 }] },
  },
  {
    name: "nested extras",
    body: { ...payload(), currencies: [{ ...payload().currencies[0], category_id: categoryId }] },
  },
])(
  "report API rejects malformed response through real transport (case $name)",
  async ({ body }) => {
    const { loadMonthlyReport } = await import("../../features/reports/api");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(Response.json(body)));
    await expect(
      loadMonthlyReport(authenticatedRequest, ledgerId, "2026-09"),
    ).rejects.toMatchObject({ kind: "contract" });
  },
);

test("report API propagates cancellation through the authenticated transport", async () => {
  const { loadMonthlyReport } = await import("../../features/reports/api");
  const pending = deferred<Response>();
  const fetcher = vi.fn().mockReturnValue(pending.promise);
  vi.stubGlobal("fetch", fetcher);
  const controller = new AbortController();
  const result = loadMonthlyReport(authenticatedRequest, ledgerId, "2026-09", controller.signal);
  const rejected = expect(result).rejects.toMatchObject({ kind: "cancelled" });
  await act(async () => {});
  expect(fetcher).toHaveBeenCalledTimes(1);
  controller.abort();
  await rejected;
  expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
  pending.resolve(Response.json(payload()));
});

test.each([
  { status: 409, code: "report_state_conflict", kind: "http" },
  { status: 503, code: "report_unavailable", kind: "unavailable" },
])(
  "shared transport retains allowlisted report outcome (case $status)",
  async ({ status, code, kind }) => {
    const { loadMonthlyReport, reportError } = await import("../../features/reports/api");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        Response.json(
          {
            error: { code, message: "synthetic private server text", details: {} },
          },
          { status, headers: { "Retry-After": "5" } },
        ),
      ),
    );
    let caught: unknown;
    try {
      await loadMonthlyReport(authenticatedRequest, ledgerId, "2026-09");
    } catch (error) {
      caught = error;
    }
    expect(caught).toMatchObject({ kind, status, code, retryAfter: 5 });
    const known = new ApiFailure(kind as "http" | "unavailable", status, code, 5);
    expect(reportError(caught)).toBe(reportError(known));
    expect(reportError(caught)).not.toContain("synthetic private");
    const hostile = Object.assign(new ApiFailure(kind as "http" | "unavailable", status, code, 5), {
      message: "synthetic private server text",
      details: { amount: "synthetic private amount" },
    });
    expect(reportError(hostile)).toBe(reportError(known));
  },
);

test("report error fallback never publishes arbitrary exception fields", async () => {
  const { reportError } = await import("../../features/reports/api");
  for (const error of [
    new Error("synthetic private report text"),
    { message: "synthetic private report text", status: 409, code: "report_state_conflict" },
    new ApiFailure("contract"),
    new ApiFailure("http", 500, "internal_error"),
  ]) {
    expect(reportError(error)).toBe("Couldn’t load the monthly report.");
  }
});

test("test_large_signed_wire_money", async () => {
  const contracts = await import("../../features/reports/contracts");
  expect(contracts.AggregateMagnitudeSchema.parse("9999999999999999999999999999999999.9999")).toBe(
    "9999999999999999999999999999999999.9999",
  );
  expect(
    contracts.AggregateSignedMoneySchema.parse("-9999999999999999999999999999999999.9999"),
  ).toBe("-9999999999999999999999999999999999.9999");
  expect(contracts.CountStringSchema.parse("9223372036854775807")).toBe("9223372036854775807");
  expect(contracts.CountStringSchema.parse("9007199254740993")).toBe("9007199254740993");
  expect(contracts.MonthlyReportSchema.parse(payload())).toEqual(payload());
});

test.each([
  ["AggregateMagnitudeSchema", "-0.0000"],
  ["AggregateMagnitudeSchema", "-0.0001"],
  ["AggregateMagnitudeSchema", "10000000000000000000000000000000000.0000"],
  ["AggregateMagnitudeSchema", "1.00000"],
  ["AggregateMagnitudeSchema", "1.000"],
  ["AggregateMagnitudeSchema", "01.0000"],
  ["AggregateMagnitudeSchema", "1e0"],
  ["AggregateMagnitudeSchema", "1,000.0000"],
  ["AggregateMagnitudeSchema", "1.0000\n"],
  ["AggregateMagnitudeSchema", 0.1],
  ["AggregateSignedMoneySchema", "-0.0000"],
  ["AggregateSignedMoneySchema", "+1.0000"],
  ["AggregateSignedMoneySchema", "-01.0000"],
  ["AggregateSignedMoneySchema", "-10000000000000000000000000000000000.0000"],
  ["AggregateSignedMoneySchema", -0.1],
  ["CountStringSchema", "9223372036854775808"],
  ["CountStringSchema", "01"],
  ["CountStringSchema", "-1"],
  ["CountStringSchema", "1.0"],
  ["CountStringSchema", "１"],
  ["CountStringSchema", 3],
] as const)(
  "strict report wire values reject lossy/noncanonical tokens (case %#)",
  async (schema, value) => {
    const contracts = await import("../../features/reports/contracts");
    expect(contracts[schema].safeParse(value).success).toBe(false);
  },
);

test("report records require exact fields at every nesting level", async () => {
  const contracts = await import("../../features/reports/contracts");
  for (const [schema, source] of [
    [contracts.MonthlyReportSchema, payload()],
    [contracts.CurrencyReportSchema, payload().currencies[0]],
    [contracts.CategoryReportSchema, payload().currencies[0].categories[0]],
  ] as const) {
    for (const field of Object.keys(source)) {
      const missing: Record<string, unknown> = { ...source };
      delete missing[field];
      expect(schema.safeParse(missing).success).toBe(false);
    }
    expect(schema.safeParse({ ...source, unknown: "synthetic" }).success).toBe(false);
  }
  const zero = {
    month: "2026-09",
    transaction_count: "1",
    currencies: [
      {
        currency: "ZZZ",
        transaction_count: "1",
        inflows: "0.0000",
        outflows: "0.0000",
        net: "0.0000",
        categories: [],
      },
    ],
  };
  expect(contracts.MonthlyReportSchema.parse(zero)).toEqual(zero);
  const empty = { month: "2026-09", transaction_count: "0", currencies: [] };
  expect(contracts.MonthlyReportSchema.parse(empty)).toEqual(empty);
});

test.each([
  ["category_id", "not-a-uuid"],
  ["category_id", "12345678-ABCD-4321-ABCD-123456789ABC"],
  ["name", ""],
  ["name", "x".repeat(101)],
  ["direction_scope", "unknown"],
  ["is_active", 1],
  ["is_unclassified", "false"],
  ["inflows", 0.3],
  ["net", "-0.0000"],
] as const)("category report metadata and amounts stay strict (case %#)", async (field, value) => {
  const { CategoryReportSchema } = await import("../../features/reports/contracts");
  const source = payload().currencies[0].categories[0];
  expect(CategoryReportSchema.safeParse({ ...source, [field]: value }).success).toBe(false);
  expect(CategoryReportSchema.safeParse({ ...source, name: "x".repeat(100) }).success).toBe(true);
});

test.each(["usd", "US", "USDD", "ＵＳＤ", "USD\n"])(
  "currency codes remain exact stored three-letter codes (case %#)",
  async (currency) => {
    const { CurrencyReportSchema } = await import("../../features/reports/contracts");
    expect(CurrencyReportSchema.safeParse({ ...payload().currencies[0], currency }).success).toBe(
      false,
    );
  },
);

test.each([
  ["0001-01", true],
  ["9999-12", true],
  ["2024-02", true],
  ["0000-01", false],
  ["10000-01", false],
  ["2026-00", false],
  ["2026-13", false],
  ["2026-9", false],
  ["２０２６-０９", false],
  ["2026-09\n", false],
  [" 2026-09", false],
  [202609, false],
] as const)("month schema enforces ASCII calendar bounds (case %#)", async (value, valid) => {
  const { MonthStringSchema } = await import("../../features/reports/contracts");
  expect(MonthStringSchema.safeParse(value).success).toBe(valid);
});

test.each([
  ["2026-10-01T00:30:00Z", "America/Chicago", "2026-09"],
  ["2026-10-01T00:30:00Z", "Pacific/Kiritimati", "2026-10"],
  ["2026-12-31T10:30:00Z", "Pacific/Kiritimati", "2027-01"],
  ["2024-02-29T12:00:00Z", "UTC", "2024-02"],
  ["0001-01-01T00:00:00Z", "UTC", "0001-01"],
  ["9999-12-31T00:00:00Z", "UTC", "9999-12"],
])(
  "ledger month follows its timezone and pads the full year (case %#)",
  async (instant, timezone, expected) => {
    const { monthForLedger } = await import("../../features/reports/contracts");
    expect(monthForLedger(new Date(instant), timezone)).toBe(expected);
  },
);

test("test_month_draft_apply_refresh", async () => {
  const current = await harness();
  const { controller, requests } = current;
  expect(controller.getSnapshot()).toMatchObject({
    tag: "ready",
    draftMonth: "2026-09",
    appliedMonth: "2026-09",
    monthError: null,
    retryAt: 0,
    resource: { tag: "loading" },
  });
  await finishInitial(current);
  const original = controller.getSnapshot().resource;
  controller.updateDraftMonth("2026-10");
  expect(requests).toHaveLength(1);
  expect(controller.getSnapshot().resource).toBe(original);
  controller.updateDraftMonth("2026-13");
  expect(await controller.applyMonth()).toBe(false);
  expect(requests).toHaveLength(1);
  expect(controller.getSnapshot().appliedMonth).toBe("2026-09");
  expect(controller.getSnapshot().resource).toBe(original);
  expect(controller.getSnapshot().monthError).toBeTruthy();

  const applied = current.queue();
  controller.updateDraftMonth("2026-10");
  const applying = controller.applyMonth();
  expect(controller.getSnapshot()).toMatchObject({
    appliedMonth: "2026-10",
    monthError: null,
    resource: { tag: "loading" },
  });
  expect("data" in controller.getSnapshot().resource).toBe(false);
  expect(requests.at(-1)?.path).toBe(`/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-10`);
  controller.updateDraftMonth("2026-11");
  applied.resolve(payload("2026-10"));
  expect(await applying).toBe(true);
  expect(controller.getSnapshot().draftMonth).toBe("2026-11");
  expect(controller.getSnapshot().resource).toEqual({ tag: "ready", data: payload("2026-10") });

  const refreshed = current.queue();
  const refreshing = controller.refresh();
  expect(controller.getSnapshot().resource).toEqual({ tag: "loading" });
  expect(controller.getSnapshot().draftMonth).toBe("2026-11");
  expect(requests.at(-1)?.path).toBe(`/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-10`);
  refreshed.resolve(payload("2026-10"));
  await refreshing;
  expect(controller.getSnapshot().resource).toEqual({ tag: "ready", data: payload("2026-10") });
  expect(requests).toHaveLength(3);
});

test("navigation retains same-scope controls and reloads the applied month once on return", async () => {
  const current = await harness();
  await finishInitial(current);
  current.controller.updateDraftMonth("2026-11");
  current.controller.setNavigation("/transactions");
  const requestsBefore = current.requests.length;
  vi.setSystemTime(new Date("2026-12-01T12:00:00Z"));
  expect(current.controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-11",
    appliedMonth: "2026-09",
  });
  expect(current.requests).toHaveLength(requestsBefore);
  const returned = current.queue();
  current.controller.setNavigation("/reports");
  current.controller.setNavigation("/reports");
  expect(current.requests).toHaveLength(requestsBefore + 1);
  expect(current.requests.at(-1)?.path).toBe(
    `/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-09`,
  );
  await act(async () => {
    returned.resolve(payload());
  });
  expect(current.controller.getSnapshot().draftMonth).toBe("2026-11");
});

test("invalid timezone fails initialization privately but an explicit valid month remains usable", async () => {
  const { monthForLedger } = await import("../../features/reports/contracts");
  expect(() => monthForLedger(new Date(), "Synthetic/PrivateInvalidZone")).toThrow();
  const current = await harness("Synthetic/PrivateInvalidZone");
  const initial = current.controller.getSnapshot();
  expect(initial).toMatchObject({ tag: "ready", draftMonth: "", appliedMonth: null });
  expect(initial.monthError).toBeTruthy();
  expect(JSON.stringify(initial)).not.toContain("PrivateInvalidZone");
  expect(current.requests).toHaveLength(0);
  current.controller.updateDraftMonth("2026-09");
  const applying = current.controller.applyMonth();
  current.initial.resolve(payload());
  expect(await applying).toBe(true);
  expect(current.controller.getSnapshot().resource).toEqual({ tag: "ready", data: payload() });
});

test("a retry is explicit and clears previous failure before publishing the full response", async () => {
  const current = await harness();
  await act(async () => {
    current.initial.reject(new Error("synthetic private failure"));
  });
  const failed = current.controller.getSnapshot();
  expect(failed.resource).toEqual({ tag: "failed", error: "Couldn’t load the monthly report." });
  expect(failed.retryAt).toBe(0);
  const retry = current.queue();
  const pending = current.controller.refresh();
  expect(current.controller.getSnapshot().resource).toEqual({ tag: "loading" });
  expect(current.requests).toHaveLength(2);
  retry.resolve(payload());
  await pending;
  expect(current.controller.getSnapshot().resource).toEqual({ tag: "ready", data: payload() });
});

test("SSR exposes the closed report snapshot and starts no request during render", async () => {
  const { MonthlyReportProvider, useMonthlyReport } =
    await import("../../features/reports/provider");
  const snapshots: ReturnType<Controller["getSnapshot"]>[] = [];
  function Probe() {
    const report = useMonthlyReport();
    snapshots.push(report.state);
    return createElement("span", null, report.state.tag);
  }
  const html = renderToString(
    createElement(
      TransactionWorkspaceProvider,
      null,
      createElement(MonthlyReportProvider, null, createElement(Probe)),
    ),
  );
  expect(html).toContain("closed");
  expect(snapshots.length).toBeGreaterThan(0);
  for (const snapshot of snapshots)
    expect(snapshot).toEqual({
      tag: "closed",
      draftMonth: "",
      appliedMonth: null,
      monthError: null,
      retryAt: 0,
      resource: { tag: "idle" },
    });
  expect(control.request).not.toHaveBeenCalled();
});

test("test_initial_month_timezone_and_strict_mode", async () => {
  const { MonthlyReportProvider, useMonthlyReport } =
    await import("../../features/reports/provider");
  const reads: { options: ApiRequest<unknown>; pending: ReturnType<typeof deferred<unknown>> }[] =
    [];
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    let body: unknown;
    if (options.path.includes("/reports/monthly?")) {
      const pending = deferred<unknown>();
      reads.push({ options, pending });
      body = await pending.promise;
    } else if (options.path.includes("/categories?")) body = { categories: [] };
    else if (options.path.includes("/payment-methods?")) body = { payment_methods: [] };
    else throw new ApiFailure("contract");
    const parsed = options.schema.safeParse(body);
    if (!parsed.success) throw new ApiFailure("contract");
    return parsed.data;
  });
  let latest!: ReportContext;
  function Probe() {
    const report = useMonthlyReport();
    useLayoutEffect(() => {
      latest = report;
    });
    return null;
  }
  const mounted = render(
    createElement(
      StrictMode,
      null,
      createElement(
        TransactionWorkspaceProvider,
        null,
        createElement(MonthlyReportProvider, null, createElement(Probe)),
      ),
    ),
  );
  await act(async () => {});
  const current = reads.filter(({ options }) => options.signal && !options.signal.aborted);
  expect(current).toHaveLength(1);
  for (const read of reads)
    expect(read.options.path).toBe(`/api/v1/ledgers/${ledgerId}/reports/monthly?month=2026-09`);
  await act(async () => {
    current[0].pending.resolve(payload());
  });
  expect(latest.getSnapshot()).toMatchObject({
    draftMonth: "2026-09",
    appliedMonth: "2026-09",
    resource: { tag: "ready", data: payload() },
  });
  await act(async () => {
    for (const read of reads)
      if (read !== current[0])
        read.pending.resolve({
          month: "2026-09",
          transaction_count: "0",
          currencies: [],
        });
  });
  expect(latest.getSnapshot().resource).toEqual({ tag: "ready", data: payload() });
  mounted.unmount();
  for (const read of reads) expect(read.options.signal?.aborted).toBe(true);
});
