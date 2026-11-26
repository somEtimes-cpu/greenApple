import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useLayoutEffect, useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
} from "../../features/transactions/workspace";
import { TransactionForm } from "../../features/transactions/transaction-form";
import { TransactionHistory } from "../../features/transactions/history";
import { TransactionDetailView } from "../../features/transactions/detail";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { AuthState } from "../../lib/auth/session";
const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(s: AuthState) => void>(),
  request: vi.fn(),
  push: vi.fn(),
  signOut: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/transactions",
  useRouter: () => ({ push: control.push }),
}));
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => ({
    state: control.state,
    getSnapshot: () => control.state,
    observeState: (observer: (s: AuthState) => void) => {
      control.observers.add(observer);
      observer(control.state);
      return () => control.observers.delete(observer);
    },
    request: control.request,
    signOut: control.signOut,
  }),
}));
const id = "00000000-0000-4000-8000-000000000001";
const time = "2026-10-08T00:00:00.123456Z";
const me = {
  user: { id, email: null, display_name: null },
  ledgers: [{ id, name: "Ledger", role: "owner" as const, base_currency: "USD", timezone: "UTC" }],
};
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
  merchant_display_name: null,
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  notes: "Saved notes",
  allocations: [{ category_id: id, amount: "1.0000" }],
  created_at: time,
  updated_at: time,
};
let workspace!: ReturnType<typeof useTransactionWorkspace>;
function Harness({ editing = false }: { editing?: boolean }) {
  const current = useTransactionWorkspace();
  useLayoutEffect(() => {
    workspace = current;
  });
  const [page, setPage] = useState("form");
  return (
    <>
      <nav>
        {["form", "history", "detail"].map((value) => (
          <button
            key={value}
            onClick={() => {
              current.setNavigation(value);
              setPage(value);
            }}
          >
            {value}
          </button>
        ))}
      </nav>
      {page === "form" ? (
        <TransactionForm transactionId={editing ? id : undefined} />
      ) : page === "history" ? (
        <TransactionHistory />
      ) : (
        <TransactionDetailView transactionId={id} />
      )}
    </>
  );
}
beforeEach(() => {
  control.state = { tag: "authenticated", pending: false, me };
  control.observers.clear();
  control.request.mockReset();
  control.signOut.mockImplementation(async () => {
    expect(
      workspace.getSnapshot().draft === null && workspace.getSnapshot().history.tag === "idle",
    ).toBe(true);
  });
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("/evidence?")
      ? { items: [], next_cursor: null }
      : options.path.includes("categories?")
        ? { categories: [category] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : options.path.includes("transactions?")
            ? {
                transactions: [detail],
                next_cursor: options.path.includes("cursor=") ? null : "opaque_page_two",
              }
            : detail,
  );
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
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});
async function mount(editing = false) {
  render(
    <TransactionWorkspaceProvider>
      <Harness editing={editing} />
    </TransactionWorkspaceProvider>,
  );
  await screen.findByRole("form", { name: "Manual transaction" });
  await act(async () => {});
}
function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
function submit() {
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
}
function writes() {
  return control.request.mock.calls.filter(
    ([options]) => options.method === "POST" || options.method === "PATCH",
  ).length;
}
const failures = [
  new ApiFailure("cancelled"),
  new ApiFailure("unavailable"),
  new ApiFailure("contract"),
  new ApiFailure("http", 500, "internal_error"),
  ...[
    "identity_provider_unavailable",
    "provisioning_unavailable",
    "category_unavailable",
    "payment_method_unavailable",
    "authorization_unavailable",
    "transaction_unavailable",
  ].map((code) => new ApiFailure("http", 503, code)),
];
test.each(failures)(
  "unknown create survives inspection, editing and Cancel-first resend (case %#)",
  async (failure) => {
    await mount();
    change("Amount", "1");
    change("Category", id);
    change("Notes", "Submitted private text");
    control.request.mockRejectedValueOnce(failure);
    submit();
    await screen.findByText(/The save may have gone through/);
    await act(async () => {});
    const original = workspace.state.draft;
    const submitted = workspace.state.save.submitted;
    fireEvent.click(screen.getByRole("button", { name: "history" }));
    await screen.findByRole("heading", { name: "History" });
    await act(async () => {});
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await act(async () => {});
    await act(async () => {
      await workspace.loadHistory();
    });
    fireEvent.click(screen.getByRole("button", { name: "detail" }));
    await screen.findByText(/Oct 8, 2026, 12:00 AM UTC/);
    fireEvent.click(screen.getByRole("button", { name: "form" }));
    await screen.findByRole("form");
    expect(
      workspace.state.draft === original &&
        workspace.state.save.tag === "uncertain" &&
        writes() === 1,
    ).toBe(true);
    change("Notes", "Edited after attempt");
    expect(workspace.state.save.submitted === submitted).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Save as another transaction" }));
    expect(document.activeElement === screen.getByRole("button", { name: "Cancel" })).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(writes() === 1 && workspace.state.save.tag === "uncertain").toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Save as another transaction" }));
    fireEvent.click(screen.getByRole("dialog").querySelectorAll("button")[1]);
    await vi.waitFor(() => expect(writes() === 2).toBe(true));
  },
);
test("beforeunload warns for dirty state, explicit discard cancels safely and sign-out purges first", async () => {
  await mount();
  change("Notes", "Dirty");
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  expect(event.defaultPrevented).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Discard" }));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(workspace.state.draft?.fields.notes === "Dirty").toBe(true);
  await act(async () => workspace.signOut());
  expect(control.signOut).toHaveBeenCalledTimes(1);
  const clean = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(clean);
  expect(!clean.defaultPrevented).toBe(true);
});
test("uncertain PATCH reviews latest separately and requires a new deliberate save without adopting matches", async () => {
  await mount(true);
  change("Notes", "Changed");
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  submit();
  await screen.findByText(/couldn’t confirm the save/i);
  fireEvent.click(screen.getByRole("button", { name: "Check latest saved version" }));
  await act(async () => {});
  expect(
    workspace.state.draft?.fields.notes === "Changed" &&
      workspace.state.save.tag === "uncertain" &&
      writes() === 1,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save reviewed changes" }));
  fireEvent.click(screen.getByRole("dialog").querySelectorAll("button")[1]);
  await vi.waitFor(() => expect(writes() === 2).toBe(true));
});
test("GET503 cooldown prevents early retries and releases without a mutation", async () => {
  await mount();
  vi.useFakeTimers();
  control.request.mockRejectedValueOnce(new ApiFailure("http", 503, "transaction_unavailable", 1));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "history" }));
  });
  const retry = screen.getByRole("button", { name: "Reload from newest" });
  expect((retry as HTMLButtonElement).disabled).toBe(true);
  const before = control.request.mock.calls.length;
  await act(async () => {
    await workspace.loadHistory();
  });
  expect(control.request.mock.calls.length === before).toBe(true);
  await act(() => vi.advanceTimersByTimeAsync(1000));
  expect(!(retry as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(retry);
  await act(async () => {});
  expect(writes() === 0).toBe(true);
});
test("navigation and account change after save resolves invalidate its redirect permission", async () => {
  await mount();
  change("Amount", "1");
  change("Category", id);
  let result!: Awaited<ReturnType<typeof workspace.saveDraft>>;
  await act(async () => {
    result = await workspace.saveDraft();
  });
  expect(result?.navigate === true).toBe(true);
  act(() => {
    workspace.setNavigation("history");
  });
  expect(result?.navigate === false).toBe(true);
  act(() => {
    control.state = { tag: "unauthenticated", pending: false };
    for (const observer of control.observers) observer(control.state);
  });
  expect(result?.navigate === false).toBe(true);
});
test.each([
  "allocation_total_mismatch",
  "allocation_category_ineligible",
  "payment_method_ineligible",
])("known 422 associates a safe local error (case %#)", async (code) => {
  await mount();
  change("Amount", "1");
  change("Category", id);
  control.request.mockRejectedValueOnce(new ApiFailure("http", 422, code));
  submit();
  const summary = await screen.findByRole("alert", { name: "Review transaction" });
  expect(
    document.activeElement === summary &&
      workspace.state.save.tag === "rejected" &&
      writes() === 1 &&
      summary.querySelector("a[href]") !== null,
  ).toBe(true);
});
test("fresh observed voided detail blocks editing and another PATCH while preserving rejected text", async () => {
  await mount(true);
  change("Notes", "Kept");
  control.request.mockResolvedValueOnce({ ...detail, status: "voided" });
  await act(async () => {
    await workspace.loadDetail(id);
  });
  expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(writes() === 0 && workspace.state.draft?.fields.notes === "Kept").toBe(true);
});
test("stale form callback cannot save a replacement draft", async () => {
  await mount();
  change("Amount", "1");
  change("Category", id);
  const original = workspace.state.draft!;
  act(() => {
    workspace.discardDraft();
    workspace.beginCreate();
  });
  change("Amount", "2");
  change("Category", id);
  await act(async () => {
    await workspace.saveDraft(false, original);
  });
  expect(writes() === 0).toBe(true);
});
test("latest membership role is checked even before its React observation", async () => {
  await mount();
  change("Amount", "1");
  change("Category", id);
  control.state = {
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [{ ...me.ledgers[0], role: "viewer" }] },
  };
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(writes() === 0).toBe(true);
});
