import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useLayoutEffect, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { TransactionForm } from "../../features/transactions/transaction-form";
import { TransactionHistory } from "../../features/transactions/history";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
  request: vi.fn(),
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: control.push }) }));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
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
const id = "00000000-0000-4000-8000-000000000001";
const other = "00000000-0000-4000-8000-000000000002";
const time = "2026-10-08T00:00:00.123456Z";
const ledger = {
  id,
  name: "Ledger",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "UTC",
};
const me = { user: { id, email: null, display_name: null }, ledgers: [ledger] };
const category = {
  id,
  name: "Ordinary",
  direction_scope: "both",
  is_system: false,
  is_active: true,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
const detail = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: time,
  merchant_display_name: "Merchant",
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  notes: null,
  allocations: [{ category_id: id, amount: "1.0000" }],
  created_at: time,
  updated_at: time,
};
let workspace!: ReturnType<typeof useTransactionWorkspace>;
let reads: number;
let read: () => Promise<unknown>;
function Harness() {
  const current = useTransactionWorkspace();
  const [page, setPage] = useState("edit");
  const { setNavigation } = current;
  useLayoutEffect(() => {
    workspace = current;
  });
  useLayoutEffect(() => setNavigation(page), [page, setNavigation]);
  return (
    <>
      <button onClick={() => setPage("history")}>History</button>
      {page === "edit" ? <TransactionForm transactionId={id} /> : <TransactionHistory />}
    </>
  );
}
function mount() {
  render(
    <TransactionWorkspaceProvider>
      <Harness />
    </TransactionWorkspaceProvider>,
  );
}
function emit(state: AuthState) {
  act(() => {
    control.state = state;
    for (const observer of control.observers) observer(state);
  });
}
function writes() {
  return control.request.mock.calls.filter(([options]) =>
    ["POST", "PATCH"].includes(options.method),
  ).length;
}
beforeEach(() => {
  control.state = { tag: "authenticated", pending: false, me };
  control.observers.clear();
  control.request.mockReset();
  reads = 0;
  read = async () => detail;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    const payload = options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : options.path.includes("transactions?")
          ? { transactions: [], next_cursor: null }
          : (reads++, await read());
    return options.schema.parse(payload);
  });
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

test("initial voided Edit shows read-only Detail recovery without creating a draft", async () => {
  read = async () => ({ ...detail, status: "voided" });
  mount();
  await act(async () => {});
  const link = screen.queryByRole("link", { name: "View read-only detail" });
  expect(
    !!link &&
      link.getAttribute("href") === `/transactions/${id}` &&
      screen.queryByRole("form") === null &&
      workspace.state.draft === null,
  ).toBe(true);
  expect(reads === 1 && writes() === 0 && !screen.queryByText("Preparing transaction…")).toBe(true);
});

test.each([
  new Error("private-sentinel"),
  new ApiFailure("http", 500, "internal_error"),
  new ApiFailure("contract"),
])(
  "initial Edit read failure offers focused sanitized explicit Retry (case %#)",
  async (failure) => {
    read = async () => {
      throw failure;
    };
    mount();
    await act(async () => {});
    const alert = screen.queryByRole("alert");
    const retry = screen.queryByRole("button", { name: "Retry loading transaction" });
    expect(
      !!alert &&
        document.activeElement === alert &&
        !alert.textContent?.includes("private-sentinel") &&
        !!retry &&
        retry.tabIndex === 0,
    ).toBe(true);
    expect(reads === 1 && writes() === 0 && screen.queryByRole("form") === null).toBe(true);
    read = async () => detail;
    fireEvent.click(retry!);
    await act(async () => {});
    expect(
      !!screen.queryByRole("form", { name: "Manual transaction" }) &&
        workspace.state.draft?.baseline?.id === id &&
        reads === 2 &&
        writes() === 0,
    ).toBe(true);
  },
);

test("initial Edit Retry honors bounded 503 cooldown and a repeated failure never loops", async () => {
  vi.useFakeTimers();
  read = async () => {
    throw new ApiFailure("unavailable", 503, "transaction_unavailable", 90);
  };
  mount();
  await act(async () => {});
  const retry = screen.queryByRole("button", {
    name: "Retry loading transaction",
  }) as HTMLButtonElement | null;
  expect(!!retry && retry.disabled && reads === 1).toBe(true);
  await act(async () => {
    await workspace.beginEdit(id);
  });
  expect(reads === 1).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(29999));
  expect(retry!.disabled && reads === 1).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(1));
  expect(!retry!.disabled).toBe(true);
  fireEvent.click(retry!);
  await act(async () => {});
  const again = screen.queryByRole("button", {
    name: "Retry loading transaction",
  }) as HTMLButtonElement | null;
  expect(
    reads === 2 && !!again && again.disabled && writes() === 0 && workspace.state.draft === null,
  ).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(60000));
  expect(reads === 2 && !again!.disabled).toBe(true);
});

test.each(["navigation", "account", "ledger"])(
  "late initial Edit Retry cannot publish into another scope (case %#)",
  async (change) => {
    read = async () => {
      throw new ApiFailure("unavailable");
    };
    mount();
    await act(async () => {});
    const retry = screen.queryByRole("button", { name: "Retry loading transaction" });
    expect(!!retry).toBe(true);
    let resolve!: (value: unknown) => void;
    const pending = new Promise((done) => {
      resolve = done;
    });
    read = () => pending;
    fireEvent.click(retry!);
    await act(async () => {});
    if (change === "navigation") fireEvent.click(screen.getByRole("button", { name: "History" }));
    else {
      read = async () => {
        throw new ApiFailure("http", 404, "not_found");
      };
      emit({
        tag: "authenticated",
        pending: false,
        me: {
          ...me,
          user: { ...me.user, id: change === "account" ? other : id },
          ledgers: [{ ...ledger, id: other }],
        },
      });
    }
    await act(async () => {
      resolve(detail);
    });
    expect(
      workspace.state.draft === null &&
        screen.queryByRole("form", { name: "Manual transaction" }) === null &&
        writes() === 0,
    ).toBe(true);
    expect(
      change === "navigation"
        ? workspace.state.detail.tag === "idle"
        : workspace.state.ledger?.id === other && workspace.state.detail.tag === "failed",
    ).toBe(true);
  },
);

test("initial confirmed Edit loads once and exposes the current authorized draft without writes", async () => {
  mount();
  await act(async () => {});
  expect(
    !!screen.queryByRole("form") &&
      workspace.state.draft?.baseline?.id === id &&
      reads === 1 &&
      writes() === 0,
  ).toBe(true);
});

test.each(["missing", "foreign"])(
  "inaccessible initial Edit stays privately unavailable without Retry (case %#)",
  async () => {
    read = async () => {
      throw new ApiFailure("http", 404, "not_found");
    };
    mount();
    await act(async () => {});
    const alert = screen.queryByRole("alert");
    expect(
      !!alert &&
        alert.textContent?.includes("unavailable") &&
        document.activeElement === alert &&
        !screen.queryByRole("button", { name: "Retry loading transaction" }),
    ).toBe(true);
    expect(workspace.state.draft === null && reads === 1 && writes() === 0).toBe(true);
  },
);

test.each([401, 403])(
  "terminal initial Edit response retains session and role protections (case %#)",
  async (status) => {
    read = async () => {
      throw new ApiFailure(
        "http",
        status,
        status === 401 ? "invalid_token" : "insufficient_ledger_role",
      );
    };
    mount();
    await act(async () => {});
    expect(
      workspace.state.draft === null &&
        screen.queryByRole("form") === null &&
        !screen.queryByRole("button", { name: "Retry loading transaction" }) &&
        reads === 1 &&
        writes() === 0,
    ).toBe(true);
    expect(status === 401 ? workspace.state.tag === "locked" : workspace.state.readOnly).toBe(true);
  },
);
