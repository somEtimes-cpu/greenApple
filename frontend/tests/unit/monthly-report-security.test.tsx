import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useLayoutEffect, type ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AuthProvider, useAuth } from "../../app/auth-provider";
import TransactionsLayout from "../../app/transactions/layout";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { ProviderObservation } from "../../lib/auth/provider";
import type { MeResponse } from "../../lib/me";

const provider = vi.hoisted(() => ({
  readCredential: vi.fn(),
  readSecurity: vi.fn().mockResolvedValue({ required: false, factors: [] }),
  verifyFactor: vi.fn(),
  signIn: vi.fn(),
  refresh: vi.fn(),
  signOut: vi.fn(),
  dispose: vi.fn(),
  listeners: new Set<(value: ProviderObservation) => void>(),
}));
const navigation = vi.hoisted(() => ({
  pathname: "/transactions/new",
  push: vi.fn(),
  replace: vi.fn(),
  refresh: vi.fn(),
  prefetch: vi.fn(),
  back: vi.fn(),
  forward: vi.fn(),
}));
vi.mock("../../lib/auth/provider", async (load) => ({
  ...(await load<typeof import("../../lib/auth/provider")>()),
  createProviderSession: () => ({
    readCredential: provider.readCredential,
    readSecurity: provider.readSecurity,
    signIn: provider.signIn,
    refresh: provider.refresh,
    signOut: provider.signOut,
    dispose: provider.dispose,
    subscribe: (listener: (value: ProviderObservation) => void) => {
      provider.listeners.add(listener);
      return () => {
        provider.listeners.delete(listener);
      };
    },
  }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => navigation.pathname,
  useRouter: () => navigation,
}));

const userId = "00000000-0000-4000-8000-000000000001";
const ledgerId = "00000000-0000-4000-8000-000000000002";
const otherLedgerId = "00000000-0000-4000-8000-000000000003";
const otherUserId = "00000000-0000-4000-8000-000000000004";
const categoryId = "00000000-0000-4000-8000-000000000005";
const transactionId = "00000000-0000-4000-8000-000000000006";
const time = "2026-09-10T12:00:00.123456Z";
const ledger = {
  id: ledgerId,
  name: "Personal",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "UTC",
};
const me: MeResponse = { user: { id: userId, email: null, display_name: null }, ledgers: [ledger] };
const category = {
  id: categoryId,
  name: "Private report category",
  direction_scope: "both",
  is_system: false,
  is_active: true,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const detail = {
  id: transactionId,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2026-09-10",
  occurred_at: null,
  merchant_display_name: null,
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  notes: "Private financial draft",
  allocations: [{ category_id: categoryId, amount: "1.0000" }],
  created_at: time,
  updated_at: time,
};
const browserStorage = (globalThis as unknown as { jsdom: { window: Window } }).jsdom.window
  .localStorage;
let profile: MeResponse;
let credential: { accessToken: string; principal: string; revision: number; expiresAt: number };
let workspace!: ReturnType<typeof useTransactionWorkspace>;
let auth!: ReturnType<typeof useAuth>;
let failWrites: boolean;
let reportQueue: ReturnType<typeof deferred<Response>>[];
const disconnects: (() => void)[] = [];

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

function gold(month = "2026-09", name = "Private monthly category") {
  return {
    month,
    transaction_count: "2",
    currencies: [
      {
        currency: "USD",
        transaction_count: "2",
        inflows: "0.3000",
        outflows: "0.1000",
        net: "0.2000",
        categories: [
          {
            category_id: categoryId,
            name,
            direction_scope: "both",
            is_active: true,
            is_unclassified: false,
            inflows: "0.3000",
            outflows: "0.1000",
            net: "0.2000",
          },
        ],
      },
    ],
  };
}

function Probe({ onRender }: { onRender?: () => void }) {
  const current = useTransactionWorkspace();
  const identity = useAuth();
  useLayoutEffect(() => {
    workspace = current;
    auth = identity;
  });
  onRender?.();
  return null;
}

function baseTree(children: ReactNode) {
  return (
    <AuthProvider>
      <TransactionWorkspaceProvider>
        <Probe />
        {children}
      </TransactionWorkspaceProvider>
    </AuthProvider>
  );
}

async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

function fillFinancialDraft() {
  act(() => {
    expect(workspace.beginCreate()).toBe(true);
  });
  const draft = workspace.getSnapshot().draft!;
  act(() =>
    workspace.updateDraft({
      ...draft,
      fields: { ...draft.fields, amount: "1", notes: "Private financial draft" },
      rows: [{ key: "row", category_id: categoryId, amount: "1" }],
    }),
  );
}

function reportRequests() {
  return vi.mocked(fetch).mock.calls.filter(([path]) => String(path).includes("/reports/monthly?"));
}

function writeRequests() {
  return vi.mocked(fetch).mock.calls.filter(([, options]) => options?.method !== "GET");
}

function expectClosed(state: unknown) {
  expect(state).toEqual({
    tag: "closed",
    draftMonth: "",
    appliedMonth: null,
    monthError: null,
    retryAt: 0,
    resource: { tag: "idle" },
  });
}

function observe(
  event: ProviderObservation["event"],
  principal = credential.principal,
  usable = true,
) {
  if (event !== "SIGNED_OUT")
    credential = { ...credential, principal, revision: credential.revision + 1 };
  act(() => {
    for (const listener of provider.listeners)
      listener({
        event,
        principal: event === "SIGNED_OUT" ? null : principal,
        revision: credential.revision,
        usable,
      });
  });
}

// This boundary deliberately permits delivery after abort, to exercise controller ownership.
function delayedRequests() {
  const queue: ReturnType<typeof deferred<unknown>>[] = [];
  const calls: ApiRequest<unknown>[] = [];
  const request = async <T,>(options: ApiRequest<T>): Promise<T> => {
    calls.push(options);
    const month = new URL(options.path, "https://greenapple.invalid").searchParams.get("month")!;
    const value = queue.length ? await queue.shift()!.promise : gold(month);
    const parsed = options.schema.safeParse(value);
    if (!parsed.success) throw new ApiFailure("contract");
    return parsed.data;
  };
  return { queue, calls, request };
}

async function mountController(request?: ReturnType<typeof delayedRequests>["request"]) {
  const controllerPath = "../../features/reports/controller";
  const { createMonthlyReportController } = (await import(
    /* @vite-ignore */ controllerPath
  )) as typeof import("../../features/reports/controller");
  const { useWorkspaceScope } = await import("../../features/transactions/workspace");
  let scope!: ReturnType<typeof useWorkspaceScope>;
  let renderObserver: (() => void) | undefined;
  function ScopeProbe() {
    const current = useWorkspaceScope();
    useLayoutEffect(() => {
      scope = current;
    });
    return <Probe onRender={() => renderObserver?.()} />;
  }
  const root = render(baseTree(<ScopeProbe />));
  await flush();
  expect(workspace.getSnapshot().tag).toBe("ready");
  const controller = createMonthlyReportController(
    { getSnapshot: auth.getSnapshot, request: request ?? auth.request },
    scope,
  );
  act(() => {
    disconnects.push(controller.connect());
    controller.setNavigation("/reports");
  });
  await flush();
  return {
    controller,
    scope,
    root,
    onRender: (listener: () => void) => {
      renderObserver = listener;
    },
  };
}

async function mountReportProvider(showView = false) {
  const providerPath = "../../features/reports/provider";
  const viewPath = "../../features/reports/monthly-report";
  const { MonthlyReportProvider, useMonthlyReport } = (await import(
    /* @vite-ignore */ providerPath
  )) as typeof import("../../features/reports/provider");
  const view = showView
    ? ((await import(
        /* @vite-ignore */ viewPath
      )) as typeof import("../../features/reports/monthly-report"))
    : null;
  const View = view?.MonthlyReportView;
  let report!: ReturnType<typeof useMonthlyReport>;
  function ReportProbe() {
    const current = useMonthlyReport();
    useLayoutEffect(() => {
      report = current;
    });
    return null;
  }
  navigation.pathname = "/reports";
  const tree = () =>
    baseTree(
      <MonthlyReportProvider>
        <ReportProbe />
        {View && <View />}
      </MonthlyReportProvider>,
    );
  const root = render(tree());
  await flush();
  return {
    get report() {
      return report;
    },
    root,
    navigate: (path: string) => {
      act(() => {
        navigation.pathname = path;
        root.rerender(tree());
      });
    },
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-15T12:00:00Z"));
  vi.stubGlobal("localStorage", browserStorage);
  browserStorage.clear();
  window.sessionStorage.clear();
  navigation.pathname = "/transactions/new";
  provider.listeners.clear();
  for (const method of [
    provider.readCredential,
    provider.signIn,
    provider.refresh,
    provider.signOut,
    provider.dispose,
  ])
    method.mockReset();
  profile = { ...me, ledgers: [...me.ledgers] };
  credential = {
    accessToken: "synthetic-report-access-token",
    principal: "A",
    revision: 1,
    expiresAt: Date.now() + 86_400_000,
  };
  provider.readCredential.mockImplementation(async () => credential);
  provider.signIn.mockImplementation(async () => credential);
  provider.refresh.mockImplementation(async () => credential);
  provider.signOut.mockResolvedValue(undefined);
  provider.dispose.mockResolvedValue(undefined);
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  failWrites = false;
  reportQueue = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const url = new URL(String(input), "https://greenapple.invalid");
      if (url.pathname === "/api/v1/me") return Response.json(profile);
      if (url.pathname.endsWith("/categories")) return Response.json({ categories: [category] });
      if (url.pathname.endsWith("/payment-methods")) return Response.json({ payment_methods: [] });
      if (url.pathname.endsWith("/reports/monthly")) {
        return reportQueue.length
          ? reportQueue.shift()!.promise
          : Response.json(gold(url.searchParams.get("month")!));
      }
      if (options?.method !== "GET") {
        if (failWrites) throw new Error("Private write failure");
        return Response.json(detail);
      }
      if (url.pathname.endsWith("/transactions"))
        return Response.json({ transactions: [], next_cursor: null });
      if (url.pathname.endsWith(`/transactions/${transactionId}`)) return Response.json(detail);
      throw new Error("Unexpected synthetic request");
    }),
  );
});

afterEach(() => {
  for (const disconnect of disconnects.splice(0)) disconnect();
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

test("test_reports_navigation_preserves_financial_draft", async () => {
  render(
    baseTree(
      <TransactionsLayout>
        <p>Financial entry</p>
      </TransactionsLayout>,
    ),
  );
  await flush();
  expect(auth.getSnapshot().tag).toBe("authenticated");
  fillFinancialDraft();
  const draftBefore = workspace.getSnapshot().draft;
  expect(draftBefore).not.toBeNull();
  expect(
    screen.getAllByRole("link", { name: "Reports" }).map((link) => link.getAttribute("href")),
  ).toEqual(["/reports"]);
  expect(workspace.getSnapshot().draft).toBe(draftBefore);
  expect(writeRequests()).toEqual([]);
});

test("test_scope_seam_purges_before_notification", async () => {
  const boundary = delayedRequests();
  const { controller, scope, onRender } = await mountController(boundary.request);
  expect(controller.getSnapshot().resource).toEqual({ tag: "ready", data: gold() });
  const stable = scope.getSnapshot();
  fillFinancialDraft();
  expect(scope.getSnapshot()).toBe(stable);
  expect(boundary.calls).toHaveLength(1);
  const order: string[] = [];
  disconnects.push(
    scope.subscribe(() => {
      if (scope.getSnapshot().tag === "closed") {
        expectClosed(controller.getSnapshot());
        order.push("scope");
      }
    }),
  );
  onRender(() => {
    if (workspace.getSnapshot().tag === "locked") {
      expectClosed(controller.getSnapshot());
      order.push("render");
    }
  });
  act(() => {
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
  });
  expectClosed(controller.getSnapshot());
  expect(order[0]).toBe("scope");
  expect(order).toContain("render");
});

test("report provider clears every field before pending external logout", async () => {
  const mounted = await mountReportProvider();
  fillFinancialDraft();
  expect(mounted.report.getSnapshot().resource).toEqual({ tag: "ready", data: gold() });
  act(() => mounted.report.updateDraftMonth("2026-10"));
  const logout = deferred<void>();
  provider.signOut.mockImplementation(() => {
    expectClosed(mounted.report.getSnapshot());
    expect(workspace.getSnapshot().draft).toBeNull();
    return logout.promise;
  });
  let finished = false;
  let pending!: Promise<void>;
  act(() => {
    pending = workspace.signOut().then(() => {
      finished = true;
    });
  });
  expectClosed(mounted.report.getSnapshot());
  await flush();
  expect(finished).toBe(false);
  expect(auth.getSnapshot().tag).toBe("unauthenticated");
  await act(async () => {
    logout.resolve();
    await pending;
  });
  expect(finished).toBe(true);
  expectClosed(mounted.report.getSnapshot());
});

test.each(["success", "error"] as const)(
  "test_stale_report_success_and_error (%s)",
  async (outcome) => {
    const boundary = delayedRequests();
    const { controller, scope } = await mountController(boundary.request);
    const owner = scope.getSnapshot();
    const obsolete = deferred<unknown>();
    const current = deferred<unknown>();
    boundary.queue.push(obsolete, current);
    let first!: Promise<boolean>;
    let second!: Promise<boolean>;
    act(() => {
      controller.updateDraftMonth("2026-10");
      first = controller.applyMonth();
    });
    expect(controller.getSnapshot().resource.tag).toBe("loading");
    act(() => {
      controller.updateDraftMonth("2026-11");
      second = controller.applyMonth();
    });
    await act(async () => {
      current.resolve(gold("2026-11", "Current private category"));
      await second;
    });
    const ready = controller.getSnapshot();
    expect(ready.resource).toEqual({
      tag: "ready",
      data: gold("2026-11", "Current private category"),
    });
    expect(boundary.calls[1].signal?.aborted).toBe(true);
    await act(async () => {
      if (outcome === "success") obsolete.resolve(gold("2026-10", "Obsolete private category"));
      else obsolete.reject(new ApiFailure("http", 401, "invalid_token"));
      await first;
    });
    expect(controller.getSnapshot()).toBe(ready);
    expect(scope.getSnapshot()).toBe(owner);
    expect(workspace.getSnapshot().tag).toBe("ready");
  },
);

test.each([401, 403, 404])("test_obsolete_denial_cannot_close_new_scope (%i)", async (status) => {
  const boundary = delayedRequests();
  const { controller, scope } = await mountController(boundary.request);
  const oldOwner = scope.getSnapshot();
  expect(oldOwner.tag).toBe("ready");
  const obsolete = deferred<unknown>();
  boundary.queue.push(obsolete);
  let pending!: Promise<void>;
  act(() => {
    pending = controller.refresh();
  });
  profile = { ...me, user: { ...me.user, id: otherUserId } };
  observe("SIGNED_IN", "B");
  expectClosed(controller.getSnapshot());
  await flush();
  const newScope = scope.getSnapshot();
  expect(newScope).toMatchObject({ tag: "ready", userId: otherUserId, ledgerId });
  expect(controller.getSnapshot().resource.tag).toBe("ready");
  const current = controller.getSnapshot();
  await act(async () => {
    obsolete.reject(
      new ApiFailure(
        "http",
        status,
        status === 401
          ? "invalid_token"
          : status === 403
            ? "insufficient_ledger_role"
            : "not_found",
      ),
    );
    await pending;
  });
  if (oldOwner.tag === "ready") act(() => scope.reject(oldOwner, "missing"));
  expect(scope.getSnapshot()).toBe(newScope);
  expect(controller.getSnapshot()).toBe(current);
  expect(workspace.getSnapshot()).toMatchObject({ tag: "ready", ledger: { id: ledgerId } });
  expect(auth.getSnapshot()).toMatchObject({
    tag: "authenticated",
    me: { user: { id: otherUserId } },
  });
});

test.each(["authentication", "permission", "missing"] as const)(
  "current report denial closes private scope (%s)",
  async (reason) => {
    const boundary = delayedRequests();
    const { controller, scope } = await mountController(boundary.request);
    const failure = deferred<unknown>();
    boundary.queue.push(failure);
    const status = reason === "authentication" ? 401 : reason === "permission" ? 403 : 404;
    let pending!: Promise<void>;
    act(() => {
      pending = controller.refresh();
    });
    await act(async () => {
      failure.reject(new ApiFailure("http", status));
      await pending;
    });
    expectClosed(controller.getSnapshot());
    expect(scope.getSnapshot()).toEqual({ tag: "closed" });
    expect(workspace.getSnapshot().ledger).toBeNull();
    const before = boundary.calls.length;
    await act(async () => {
      controller.updateDraftMonth("2026-10");
      await controller.applyMonth();
      await controller.refresh();
    });
    observe("TOKEN_REFRESHED");
    await flush();
    expectClosed(controller.getSnapshot());
    expect(boundary.calls).toHaveLength(before);
  },
);

test("ledger switch and current missing-ledger denial discard old report controls", async () => {
  profile = { ...me, ledgers: [ledger, { ...ledger, id: otherLedgerId }] };
  const boundary = delayedRequests();
  const { controller, scope } = await mountController(boundary.request);
  expectClosed(controller.getSnapshot());
  act(() => {
    expect(workspace.selectLedger(ledgerId)).toBe(true);
  });
  await flush();
  act(() => controller.updateDraftMonth("2026-10"));
  await act(async () => {
    await controller.applyMonth();
  });
  expect(controller.getSnapshot().appliedMonth).toBe("2026-10");
  const oldOwner = scope.getSnapshot();
  act(() => {
    expect(workspace.selectLedger(otherLedgerId)).toBe(true);
  });
  expect(JSON.stringify(controller.getSnapshot())).not.toContain("2026-10");
  await flush();
  expect(controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-09",
    appliedMonth: "2026-09",
  });
  expect(new URL(boundary.calls.at(-1)!.path, "https://greenapple.invalid").pathname).toBe(
    `/api/v1/ledgers/${otherLedgerId}/reports/monthly`,
  );
  if (oldOwner.tag === "ready") act(() => scope.reject(oldOwner, "permission"));
  expect(workspace.getSnapshot().ledger?.id).toBe(otherLedgerId);
  const current = scope.getSnapshot();
  if (current.tag === "ready") act(() => scope.reject(current, "missing"));
  expectClosed(controller.getSnapshot());
  expect(workspace.getSnapshot().ledger).toBeNull();
});

test("fresh membership snapshot cannot restore a removed ledger report or draft", async () => {
  const boundary = delayedRequests();
  const { controller, scope } = await mountController(boundary.request);
  fillFinancialDraft();
  act(() => controller.updateDraftMonth("2026-10"));
  await act(async () => {
    await controller.applyMonth();
  });
  expect(controller.getSnapshot().appliedMonth).toBe("2026-10");
  profile = { ...me, ledgers: [{ ...ledger, id: otherLedgerId, name: "Remaining" }] };
  act(() => {
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
  });
  expectClosed(controller.getSnapshot());
  act(() => {
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
  });
  await flush();
  expect(scope.getSnapshot()).toMatchObject({ tag: "ready", ledgerId: otherLedgerId });
  expect(workspace.getSnapshot().draft).toBeNull();
  expect(controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-09",
    appliedMonth: "2026-09",
    resource: { tag: "ready", data: gold() },
  });
  expect(new URL(boundary.calls.at(-1)!.path, "https://greenapple.invalid").pathname).toBe(
    `/api/v1/ledgers/${otherLedgerId}/reports/monthly`,
  );
  expect(JSON.stringify(controller.getSnapshot())).not.toContain("2026-10");
});

test("navigation cancels reads while preserving draft and uncertain write snapshots", async () => {
  const boundary = delayedRequests();
  const { controller } = await mountController(boundary.request);
  fillFinancialDraft();
  failWrites = true;
  await act(async () => {
    await workspace.saveDraft();
    await workspace.loadDetail(transactionId);
    await workspace.voidDetail(transactionId);
  });
  const financial = workspace.getSnapshot();
  expect(financial.save.tag).toBe("uncertain");
  expect(financial.voidAttempt.tag).toBe("uncertain");
  const writes = writeRequests().length;
  const obsolete = deferred<unknown>();
  boundary.queue.push(obsolete);
  let pending!: Promise<void>;
  act(() => {
    pending = controller.refresh();
    controller.updateDraftMonth("2026-10");
    controller.setNavigation("/transactions");
    workspace.setNavigation("/transactions");
  });
  expect(boundary.calls.at(-1)!.signal?.aborted).toBe(true);
  await act(async () => {
    obsolete.resolve(gold("2026-09", "Navigation-obsolete category"));
    await pending;
  });
  expect(JSON.stringify(controller.getSnapshot())).not.toContain("Navigation-obsolete category");
  act(() => {
    workspace.setNavigation("/reports");
    controller.setNavigation("/reports");
  });
  await flush();
  expect(controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-10",
    appliedMonth: "2026-09",
    resource: { tag: "ready", data: gold() },
  });
  expect(workspace.getSnapshot().draft).toBe(financial.draft);
  expect(workspace.getSnapshot().save.submitted).toBe(financial.save.submitted);
  expect(workspace.getSnapshot().save.tag).toBe("uncertain");
  expect(workspace.getSnapshot().voidAttempt).toBe(financial.voidAttempt);
  await act(async () => {
    await workspace.saveDraft();
    await workspace.voidDetail(transactionId);
  });
  expect(writeRequests()).toHaveLength(writes);
});

test.each([
  { retry: 0, seconds: 1 },
  { retry: 2, seconds: 2 },
  { retry: 90, seconds: 30 },
])("test_report_cooldown_guards_all_actions (case %#)", async ({ retry, seconds }) => {
  const boundary = delayedRequests();
  const { controller } = await mountController(boundary.request);
  const failed = deferred<unknown>();
  boundary.queue.push(failed);
  let pending!: Promise<void>;
  act(() => {
    pending = controller.refresh();
  });
  await act(async () => {
    failed.reject(new ApiFailure("unavailable", 503, "report_unavailable", retry));
    await pending;
  });
  const deadline = Date.now() + seconds * 1000;
  const resource = controller.getSnapshot().resource;
  expect(resource.tag).toBe("failed");
  expect(controller.getSnapshot().retryAt).toBe(deadline);
  act(() => controller.updateDraftMonth("2026-10"));
  const calls = boundary.calls.length;
  await act(async () => {
    expect(await controller.applyMonth()).toBe(false);
    await controller.refresh();
    await controller.refresh();
  });
  expect(controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-10",
    appliedMonth: "2026-09",
    retryAt: deadline,
  });
  expect(controller.getSnapshot().resource).toBe(resource);
  act(() => {
    controller.setNavigation("/transactions");
    controller.setNavigation("/reports");
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(seconds * 1000);
  });
  expect(boundary.calls).toHaveLength(calls);
  expect(controller.getSnapshot().retryAt).toBe(deadline);
  await act(async () => {
    await controller.refresh();
  });
  expect(boundary.calls).toHaveLength(calls + 1);
  expect(controller.getSnapshot()).toMatchObject({
    draftMonth: "2026-10",
    appliedMonth: "2026-09",
    resource: { tag: "ready", data: gold() },
  });
});

test("cooldown view keeps focus and guards auto-apply Refresh and Retry handlers", async () => {
  const first = deferred<Response>();
  reportQueue.push(first);
  const mounted = await mountReportProvider(true);
  await act(async () => {
    first.resolve(
      Response.json(
        {
          error: { code: "report_unavailable", message: "Private unsafe server copy", details: {} },
        },
        { status: 503, headers: { "Retry-After": "2" } },
      ),
    );
  });
  await flush();
  const applied = mounted.report.getSnapshot().appliedMonth;
  const failed = mounted.report.getSnapshot().resource;
  const count = reportRequests().length;
  fireEvent.change(screen.getByLabelText("Month", { exact: true }), {
    target: { value: "2026-10" },
  });
  await flush();
  expect(reportRequests()).toHaveLength(count);
  expect(mounted.report.getSnapshot().appliedMonth).toBe(applied);
  expect(mounted.report.getSnapshot().resource).toBe(failed);
  for (const name of ["Refresh", "Retry"]) {
    const button = screen.getByRole("button", { name });
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect((button as HTMLButtonElement).disabled).toBe(false);
    button.focus();
    fireEvent.click(button);
    await flush();
    expect(document.activeElement).toBe(button);
    expect(mounted.report.getSnapshot().appliedMonth).toBe(applied);
    expect(mounted.report.getSnapshot().resource).toBe(failed);
  }
  expect(reportRequests()).toHaveLength(count);
  expect(document.body.textContent).not.toContain("Private unsafe server copy");
  const deadline = mounted.report.getSnapshot().retryAt;
  mounted.navigate("/transactions");
  mounted.navigate("/reports");
  await flush();
  expect(mounted.report.getSnapshot().retryAt).toBe(deadline);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2000);
  });
  expect(reportRequests()).toHaveLength(count);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await flush();
  expect(reportRequests()).toHaveLength(count + 1);
  expect(mounted.report.getSnapshot()).toMatchObject({
    draftMonth: "2026-10",
    resource: { tag: "ready", data: gold() },
  });
});

test("provider unmount aborts pending report and clears the retained model", async () => {
  const mounted = await mountReportProvider();
  const report = mounted.report;
  const obsolete = deferred<Response>();
  reportQueue.push(obsolete);
  let pending!: Promise<void>;
  act(() => {
    pending = report.refresh();
  });
  await flush();
  const request = reportRequests().at(-1)!;
  expect(report.getSnapshot().resource.tag).toBe("loading");
  mounted.root.unmount();
  expect(request[1]?.signal?.aborted).toBe(true);
  expectClosed(report.getSnapshot());
  await act(async () => {
    obsolete.resolve(Response.json(gold("2026-09", "Unmounted private category")));
    await pending;
  });
  expectClosed(report.getSnapshot());
  expect(provider.listeners.size).toBe(0);
});

test("report data failures and month controls stay out of URLs storage history and logs", async () => {
  const boundary = delayedRequests();
  const { controller } = await mountController(boundary.request);
  const storage = vi.spyOn(Storage.prototype, "setItem");
  const push = vi.spyOn(window.history, "pushState");
  const replace = vi.spyOn(window.history, "replaceState");
  const diagnostics = [
    vi.spyOn(console, "log"),
    vi.spyOn(console, "info"),
    vi.spyOn(console, "warn"),
    vi.spyOn(console, "error"),
    vi.spyOn(console, "debug"),
  ];
  const beforeUrl = window.location.href;
  const beforeLocal = { ...browserStorage };
  const beforeSession = { ...window.sessionStorage };
  const beforeHistory = window.history.state;
  const privateFailure = deferred<unknown>();
  boundary.queue.push(privateFailure);
  act(() => controller.updateDraftMonth("2026-10"));
  let pending!: Promise<boolean>;
  act(() => {
    pending = controller.applyMonth();
  });
  await act(async () => {
    privateFailure.reject(new Error(`Private report exception ${ledgerId} 0.3000 2026-10`));
    await pending;
  });
  expect(controller.getSnapshot().resource).toEqual({
    tag: "failed",
    error: "Couldn’t load the monthly report.",
  });
  await act(async () => {
    await controller.refresh();
  });
  act(() => {
    controller.setNavigation("/transactions");
    controller.setNavigation("/reports");
  });
  await flush();
  expect(window.location.href).toBe(beforeUrl);
  expect(window.history.state).toBe(beforeHistory);
  expect({ ...browserStorage }).toEqual(beforeLocal);
  expect({ ...window.sessionStorage }).toEqual(beforeSession);
  expect(storage).not.toHaveBeenCalled();
  expect(push).not.toHaveBeenCalled();
  expect(replace).not.toHaveBeenCalled();
  for (const diagnostic of diagnostics) expect(diagnostic).not.toHaveBeenCalled();
  expect(navigation.push).not.toHaveBeenCalled();
  expect(navigation.replace).not.toHaveBeenCalled();
  expect(writeRequests()).toEqual([]);
});
