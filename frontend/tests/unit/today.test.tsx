import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useLayoutEffect } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import Home from "../../app/page";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { purgeRollingMoney } from "../../components/ui/rolling-money";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
import { ledger, user, list, deferred, flush } from "./evidence-support";
import { reportGold } from "../e2e/report-support";
import { fallback, proposalFixture } from "../e2e/proposal-support";

const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
  request: vi.fn(),
  search: "",
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: control.push, replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(control.search),
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    state: control.state,
    getSnapshot: () => control.state,
    observeState: (observer: (state: AuthState) => void) => {
      control.observers.add(observer);
      observer(control.state);
      return () => control.observers.delete(observer);
    },
    request: control.request,
    signOut: async () => {},
  }),
}));

const secondLedger = {
  ...ledger,
  id: "00000000-0000-4000-8000-000000000099",
  name: "Other ledger",
};
const categories = [fallback];
const methods = [
  {
    id: user.id,
    type: "cash",
    nickname: null,
    network: null,
    last_four: null,
    institution: null,
    active: true,
    created_at: fallback.created_at,
    updated_at: fallback.updated_at,
  },
];
const reads = ["reports/monthly", "evidence/bundles", "transactions?", "monthly-targets"];
function response(options: ApiRequest<unknown>) {
  const url = new URL(options.path, "https://test.invalid");
  const month = url.searchParams.get("month")!;
  if (options.path.includes("categories?")) return { categories };
  if (options.path.includes("payment-methods?")) return { payment_methods: methods };
  if (options.path.includes("reports/monthly")) return reportGold(month);
  if (options.path.includes("monthly-targets"))
    return {
      month,
      currency: "USD",
      target: {
        id: user.id,
        month,
        currency: "USD",
        target_amount: "3600.0000",
        notes: null,
        created_at: "2026-10-01T00:00:00.000000Z",
        updated_at: "2026-10-01T00:00:00.000000Z",
      },
    };
  if (options.path.includes("evidence/bundles"))
    return {
      ...list,
      items: ["queued", "interpreting", "review_required", "extracting", "saved"].map(
        (status, index) => ({
          ...list.items[0],
          id: `00000000-0000-4000-8000-00000000010${index}`,
          title: `Receipt ${index}`,
          status,
          pending_proposal_id: status === "review_required" ? user.id : null,
        }),
      ),
    };
  if (options.path.includes("transactions?"))
    return {
      transactions: Array.from({ length: 7 }, (_, index) => {
        return {
          id: `00000000-0000-4000-8000-00000000020${index}`,
          merchant_display_name: `Payment ${index}`,
          payment_method_id: methods[0].id,
          direction: "outflow",
          transaction_kind: "purchase",
          amount: "1.0000",
          currency: "USD",
          occurred_on: "2026-10-31",
          occurred_at: null,
          source_name: null,
          status: "confirmed",
          created_at: fallback.created_at,
          updated_at: fallback.updated_at,
        };
      }),
      next_cursor: null,
    };
  throw new Error("Unexpected request");
}
let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Probe() {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  return null;
}
function mount() {
  return render(
    <TransactionWorkspaceProvider>
      <Probe />
      <Home />
    </TransactionWorkspaceProvider>,
  );
}
function emit(state: AuthState) {
  control.state = state;
  for (const observer of control.observers) observer(state);
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-01T02:00:00Z"));
  control.state = { tag: "authenticated", pending: false, me: { user, ledgers: [ledger] } };
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = false;
    },
  });
  control.observers.clear();
  control.search = "";
  control.push.mockClear();
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.schema.parse(response(options)),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  purgeRollingMoney();
});

test("Today uses ledger-local date, base-currency totals, bounded shared rows and reference target", async () => {
  mount();
  await act(flush);
  expect(screen.getByRole("heading", { name: "Today", level: 1 })).toBeTruthy();
  expect(screen.getByText("Saturday, October 31").getAttribute("datetime")).toBe("2026-10-31");
  const instrument = screen.getByRole("region", { name: "October summary" });
  for (const amount of ["$0.3001", "+$1.1002", "+$0.8001"])
    expect(within(instrument).getByRole("img", { name: amount })).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "1 more currency in Reports →" }).getAttribute("href"),
  ).toBe("/reports");
  expect(
    screen
      .getByRole("region", { name: "Describe a payment" })
      .contains(screen.getByRole("form", { name: "Describe a transaction" })),
  ).toBe(true);
  const latest = screen.getByRole("region", { name: "Recent payments" });
  expect(latest.querySelectorAll(".history-row")).toHaveLength(5);
  expect(within(latest).getByRole("link", { name: "Payment 0" }).getAttribute("href")).toBe(
    "/transactions/00000000-0000-4000-8000-000000000200",
  );
  expect(latest.textContent).toContain("Cash");
  const waiting = screen.getByRole("region", { name: "Receipts in progress" });
  expect(within(waiting).getAllByRole("article")).toHaveLength(3);
  expect(within(waiting).getByRole("link", { name: "Check it" }).getAttribute("href")).toBe(
    "/evidence?review=00000000-0000-4000-8000-000000000102",
  );
  expect(
    within(screen.getByRole("region", { name: "October target" })).getByRole("img", {
      name: "$3,600.00",
    }),
  ).toBeTruthy();
  expect(screen.queryByRole("progressbar")).toBeNull();
  for (const read of reads)
    expect(control.request.mock.calls.filter(([o]) => o.path.includes(read))).toHaveLength(1);
  expect(control.request).toHaveBeenCalledTimes(6); // Four regions plus the existing workspace references.
  for (const [options] of control.request.mock.calls) expect(options.cache).toBe("no-store");
  await act(async () => {
    await vi.advanceTimersByTimeAsync(120_000);
  });
  expect(control.request).toHaveBeenCalledTimes(6);
});

test("each read region has its own shaped loading state; the composer is available immediately", () => {
  control.request.mockImplementation(() => new Promise(() => {}));
  mount();
  for (const label of [
    "Loading monthly summary…",
    "Loading waiting receipts…",
    "Loading latest transactions…",
    "Loading monthly target…",
  ])
    expect(screen.getByText(label).closest(".today-skeleton")).toBeTruthy();
  expect(screen.getByLabelText("Quick add")).toBeTruthy();
});

test.each([false, true])(
  "empty regions explain their content and hide forbidden actions for viewer=%s",
  async (viewer) => {
    if (control.state.tag === "authenticated" && viewer)
      control.state.me.ledgers[0] = { ...ledger, role: "viewer" };
    control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
      const body = response(options);
      if (options.path.includes("reports/monthly"))
        return { ...reportGold("2026-10"), currencies: [] };
      if (options.path.includes("transactions?")) return { transactions: [], next_cursor: null };
      if (options.path.includes("evidence/bundles")) return { items: [], next_cursor: null };
      if (options.path.includes("monthly-targets"))
        return { month: "2026-10", currency: "USD", target: null };
      return body;
    });
    mount();
    await act(flush);
    expect(screen.getByText(/all caught up/)).toBeTruthy();
    expect(screen.getByText(/No payments yet/)).toBeTruthy();
    expect(screen.getByText("No target set for October.")).toBeTruthy();
    expect(screen.getByText(/Nothing in USD yet this month/)).toBeTruthy();
    expect(!!screen.queryByLabelText("Quick add")).toBe(!viewer);
    for (const action of ["Add a receipt", "Add a payment", "Set a target"])
      expect(screen.queryAllByRole("link", { name: action }).length > 0).toBe(!viewer);
    expect(
      within(screen.getByRole("region", { name: "October target" }))
        .getByRole("link", { name: "Targets" })
        .getAttribute("href"),
    ).toBe("/targets");
  },
);

test.each(reads)("only the failed %s region retries on demand", async (failed) => {
  let failing = true;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (failing && options.path.includes(failed)) throw new ApiFailure("unavailable");
    return options.schema.parse(response(options));
  });
  mount();
  await act(flush);
  const retry = screen.getByRole("button", { name: "Retry" });
  expect(retry.closest('[role="alert"]')).toBeTruthy();
  failing = false;
  fireEvent.click(retry);
  await act(flush);
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  for (const read of reads)
    expect(control.request.mock.calls.filter(([o]) => o.path.includes(read))).toHaveLength(
      read === failed ? 2 : 1,
    );
});

test.each(["ledger", "session"])(
  "purges completed regions and the composer on %s change",
  async (change) => {
    mount();
    await act(flush);
    fireEvent.change(screen.getByLabelText("Quick add"), { target: { value: "private draft" } });
    const first = control.request.mock.calls.map(([o]) => o);
    control.request.mockImplementation(() => new Promise(() => {}));
    act(() => {
      if (change === "session") emit({ tag: "unauthenticated", pending: false });
      else {
        emit({
          tag: "authenticated",
          pending: false,
          me: { user, ledgers: [ledger, secondLedger] },
        });
        workspace.selectLedger(secondLedger.id);
      }
    });
    await act(flush);
    for (const text of ["Payment 0", "Receipt 0", "private draft", "$3,600.00"])
      expect(screen.queryByText(text)).toBeNull();
    const later = control.request.mock.calls.slice(first.length).map(([o]) => o);
    if (change === "session") expect(later).toHaveLength(0);
    else
      for (const read of reads)
        expect(
          later.filter((o) => o.path.includes(read) && o.path.includes(secondLedger.id)),
        ).toHaveLength(1);
    expect(later.some((o) => o.path.includes(ledger.id))).toBe(false);
  },
);

test("late results after scope closure cannot repopulate any region or start more reads", async () => {
  const pending = deferred<void>();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    await pending.promise;
    return options.schema.parse(response(options));
  });
  mount();
  const started = control.request.mock.calls.length;
  act(() => emit({ tag: "unauthenticated", pending: false }));
  expect(control.request.mock.calls.every(([o]) => o.signal.aborted)).toBe(true);
  await act(async () => {
    pending.resolve();
    await flush();
  });
  expect(document.querySelector(".today-workspace")).toBeNull();
  expect(control.request).toHaveBeenCalledTimes(started);
});

test("changing ledger aborts in-flight reads, reads each new region once and rejects old replies", async () => {
  const pending = deferred<void>();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.includes(ledger.id)) await pending.promise;
    return options.schema.parse(response(options));
  });
  mount();
  const oldRequests = control.request.mock.calls.map(([options]) => options);
  act(() => {
    emit({ tag: "authenticated", pending: false, me: { user, ledgers: [ledger, secondLedger] } });
    workspace.selectLedger(secondLedger.id);
  });
  await act(flush);
  expect(oldRequests.every((options) => options.signal.aborted)).toBe(true);
  for (const read of reads)
    expect(
      control.request.mock.calls.filter(
        ([options]) => options.path.includes(secondLedger.id) && options.path.includes(read),
      ),
    ).toHaveLength(1);
  const snapshot = document.querySelector(".today-workspace")!.innerHTML;
  const count = control.request.mock.calls.length;
  await act(async () => {
    pending.resolve();
    await flush();
  });
  expect(document.querySelector(".today-workspace")!.innerHTML).toBe(snapshot);
  expect(control.request).toHaveBeenCalledTimes(count);
});

test("a failed receipt with a pending proposal remains reviewable without claiming Ready", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("evidence/bundles")
      ? { ...list, items: [{ ...list.items[0], status: "failed", pending_proposal_id: user.id }] }
      : response(options),
  );
  mount();
  await act(flush);
  const waiting = screen.getByRole("region", { name: "Receipts in progress" });
  expect(within(waiting).getByText("Failed")).toBeTruthy();
  expect(within(waiting).getByRole("link", { name: "Check it" })).toBeTruthy();
  expect(within(waiting).queryByRole("img", { name: "Ready to check" })).toBeNull();
});

test("Today reads unfiltered latest without discarding retained History filters", async () => {
  control.search = "ledgers";
  const root = mount();
  await act(flush);
  act(() => {
    workspace.setNavigation("/transactions");
    workspace.updateHistoryFilterDraft({
      date_from: "",
      date_to: "",
      direction: "inflow",
      category_id: "",
    });
  });
  await act(async () => {
    await workspace.applyHistoryFilters();
  });
  act(() => workspace.setNavigation("/"));
  control.search = "";
  root.rerender(
    <TransactionWorkspaceProvider>
      <Probe />
      <Home />
    </TransactionWorkspaceProvider>,
  );
  await act(flush);
  const paths = control.request.mock.calls
    .filter(([o]) => o.path.includes("transactions?"))
    .map(([o]) => o.path);
  expect(paths[0]).toContain("direction=inflow");
  expect(paths.at(-1)).not.toContain("direction=");
  expect(workspace.state.historyFilters).toEqual({ direction: "inflow" });
});

test("the existing composer keeps pending, failure, retry and review behavior", async () => {
  mount();
  await act(flush);
  const pending = deferred<unknown>();
  control.request.mockImplementationOnce(() => pending.promise);
  fireEvent.change(screen.getByLabelText("Quick add"), {
    target: { value: "paid 18 for lunch" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Make a draft" }));
  expect(screen.getByRole("button", { name: "Making a draft…" }).hasAttribute("disabled")).toBe(
    true,
  );
  await act(async () => {
    pending.reject(new ApiFailure("unavailable"));
    await flush();
  });
  expect(screen.getByText(/The draft could not be confirmed/)).toBeTruthy();
  control.request.mockResolvedValueOnce({
    ...proposalFixture(),
    origin: "natural_language",
    evidence_bundle_id: null,
  });
  // The existing controller owns the server/error cooldown.
  await act(async () => {
    await vi.advanceTimersByTimeAsync(31_000);
  });
  fireEvent.click(screen.getByRole("button", { name: "Make a draft" }));
  await act(flush);
  expect(screen.getByRole("dialog")).toBeTruthy();
});

test("no selected ledger keeps the same picker; once open, top left goes home", async () => {
  control.state = {
    tag: "authenticated",
    pending: false,
    me: { user, ledgers: [ledger, secondLedger] },
  };
  mount();
  await act(flush);
  expect(screen.getByRole("heading", { name: "Choose ledger" })).toBeTruthy();
  expect(control.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: `Open ledger: ${ledger.name}` }));
  expect(control.push).toHaveBeenCalledWith("/transactions");
  expect(document.querySelector(".top-bar-ledger")?.getAttribute("href")).toBe("/");
  // Switching ledgers stays one step away in the Account menu.
  expect(document.querySelector(".account-menu-content a[href='/?ledgers']")?.textContent).toBe(
    "Choose ledger",
  );
});

test("Today shares the page heading and preserves container focus without scrolling under the bar", () => {
  const focus = vi.spyOn(HTMLElement.prototype, "focus");
  try {
    mount();
    const heading = screen.getByRole("heading", { name: "Today", level: 1 });
    expect(heading.parentElement?.classList.contains("page-title")).toBe(true);
    expect(heading.parentElement?.querySelector("time")).toBeTruthy();
    expect(focus).toHaveBeenCalledWith({ preventScroll: true });
    expect(document.activeElement?.contains(heading)).toBe(true);
  } finally {
    focus.mockRestore();
  }
});

test("Today composer uses one heading label and an enabled secondary action; blank text makes no request", async () => {
  mount();
  await act(flush);
  const composer = screen.getByRole("region", { name: "Describe a payment" });
  const heading = within(composer).getByRole("heading", { name: "Quick add" });
  const input = within(composer).getByRole("textbox", { name: "Quick add" });
  expect(input.getAttribute("aria-labelledby")).toBe(heading.id);
  expect(composer.querySelector("label")).toBeNull();
  expect(input.getAttribute("aria-describedby")).toBeTruthy();
  expect(input.hasAttribute("required")).toBe(true);
  const submit = within(composer).getByRole("button", { name: "Make a draft" });
  expect(submit.hasAttribute("disabled")).toBe(false);
  expect(submit.classList.contains("ui-button-secondary")).toBe(true);
  const calls = control.request.mock.calls.length;
  fireEvent.change(input, { target: { value: "   " } });
  fireEvent.submit(screen.getByRole("form", { name: "Describe a transaction" }));
  await act(flush);
  expect(control.request).toHaveBeenCalledTimes(calls);
  expect(screen.getByText("Describe the transaction in 1 to 4,000 characters.")).toBeTruthy();
});
