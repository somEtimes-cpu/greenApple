import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { TransactionForm } from "../../features/transactions/transaction-form";
import { parseDraftMoney } from "../../features/transactions/money";
import type { AuthState } from "../../lib/auth/session";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { DescribeIt } from "../../features/proposals/describe-it";
import { proposalFixture } from "../e2e/proposal-support";
const control = vi.hoisted(() => ({
  state: { tag: "initializing", pending: false } as AuthState,
  observers: new Set<(state: AuthState) => void>(),
  request: vi.fn(),
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: control.push }) }));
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
  merchant_display_name: "Merchant",
  source_name: "Source",
  payment_method_id: null,
  status: "confirmed",
  notes: "Notes",
  allocations: [{ category_id: id, amount: "1.0000" }],
  created_at: time,
  updated_at: time,
};
beforeEach(() => {
  control.state = { tag: "authenticated", pending: false, me };
  control.observers.clear();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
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
afterEach(cleanup);
async function mount(transactionId?: string) {
  render(
    <TransactionWorkspaceProvider>
      <TransactionForm transactionId={transactionId} />
    </TransactionWorkspaceProvider>,
  );
  await screen.findByRole("form", { name: "Manual transaction" });
  await act(async () => {});
}
// Label queries over the whole form are slow once it holds many split rows, so
// find the field first and resolve the label-to-control link inside it.
function change(label: string, value: string) {
  const field = screen
    .getAllByText(label, { selector: "label" })
    .map((element) => element.closest<HTMLElement>(".form-field"))
    .find(Boolean);
  fireEvent.change(within(field ?? document.body).getByLabelText(label), { target: { value } });
}
function mutations() {
  return control.request.mock.calls.filter(
    ([options]) => options.method === "POST" || options.method === "PATCH",
  );
}

test("Describe it opens the shared review while the manual draft remains unchanged", async () => {
  const root = render(
    <TransactionWorkspaceProvider>
      <DescribeIt />
      <TransactionForm />
    </TransactionWorkspaceProvider>,
  );
  const manual = await screen.findByRole("form", { name: "Manual transaction" });
  await act(async () => {});
  fireEvent.change(within(manual).getByLabelText("Amount"), { target: { value: "77" } });
  fireEvent.change(within(manual).getByLabelText("Merchant"), {
    target: { value: "Manual draft" },
  });
  fireEvent.change(screen.getByLabelText("Quick add"), {
    target: { value: "paid 18 cash yesterday" },
  });
  const raw = proposalFixture();
  const proposal = { ...raw, origin: "natural_language", evidence_bundle_id: null };
  control.request.mockResolvedValueOnce(proposal);
  fireEvent.submit(screen.getByRole("form", { name: "Describe a transaction" }));
  const review = await screen.findByRole("form", { name: "Proposal review" });
  expect((within(review).getByLabelText("Amount") as HTMLInputElement).value).toBe("54.7525");
  expect((within(manual).getByLabelText("Amount") as HTMLInputElement).value).toBe("77");
  expect((within(manual).getByLabelText("Merchant") as HTMLInputElement).value).toBe(
    "Manual draft",
  );
  fireEvent.click(within(review).getByRole("button", { name: "Reject" }));
  control.request.mockResolvedValueOnce({ ...proposal, status: "rejected" });
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Reject proposal?" })).getByRole("button", {
      name: "Reject",
    }),
  );
  await act(async () => {});
  expect(screen.queryByRole("form", { name: "Proposal review" })).toBeNull();
  expect((screen.getByLabelText("Quick add") as HTMLTextAreaElement).value).toBe("");
  expect((within(manual).getByLabelText("Merchant") as HTMLInputElement).value).toBe(
    "Manual draft",
  );
  expect(mutations().map(([request]) => request.path)).toEqual([
    `/api/v1/ledgers/${id}/proposals`,
    `/api/v1/ledgers/${id}/proposals/${proposal.id}/reject`,
  ]);
  root.unmount();
});

test("Describe it hides for viewers and removes private text on session loss", async () => {
  const root = render(
    <TransactionWorkspaceProvider>
      <DescribeIt />
    </TransactionWorkspaceProvider>,
  );
  const input = await screen.findByLabelText("Quick add");
  expect(input.getAttribute("maxlength")).toBe("4000");
  fireEvent.change(input, { target: { value: "private description" } });
  await act(async () => {
    control.state = {
      tag: "authenticated",
      pending: false,
      me: { ...me, ledgers: [{ ...me.ledgers[0], role: "viewer" }] },
    };
    for (const observer of control.observers) observer(control.state);
  });
  expect(screen.queryByLabelText("Quick add")).toBeNull();
  await act(async () => {
    control.state = { tag: "authenticated", pending: false, me };
    for (const observer of control.observers) observer(control.state);
  });
  expect(((await screen.findByLabelText("Quick add")) as HTMLTextAreaElement).value).toBe("");
  root.unmount();
});
test("defaults and controlled exact text produce complete create with one full Category", async () => {
  await mount();
  const amount = screen.getByLabelText("Amount") as HTMLInputElement;
  expect(
    amount.type === "text" &&
      amount.inputMode === "decimal" &&
      amount.value === "" &&
      (screen.getByLabelText("Currency") as HTMLInputElement).value === "USD",
  ).toBe(true);
  expect(
    (screen.getByLabelText("Out") as HTMLInputElement).checked &&
      (screen.getByLabelText("Kind") as HTMLSelectElement).value === "purchase",
  ).toBe(true);
  change("Amount", "0.1");
  change("Category", id);
  change("Amount", "0.3");
  fireEvent.blur(amount);
  expect(amount.value === "0.30").toBe(true);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
  const json = mutations()[0][0].json;
  expect(
    json.amount === "0.3000" &&
      json.allocations[0].amount === "0.3000" &&
      !Object.hasOwn(json, "status") &&
      json.notes === null &&
      json.occurred_at === null,
  ).toBe(true);
});
test("entry uses shared controls in reading order and keeps secondary fields in More", async () => {
  control.state = {
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [{ ...me.ledgers[0], base_currency: "EUR" }] },
  };
  await mount();
  const form = screen.getByRole("form", { name: "Manual transaction" });
  const more = screen.getByText("More").parentElement as HTMLDetailsElement;
  expect(more.open).toBe(false);
  const controls = [
    screen.getByRole("group", { name: "Direction" }),
    screen.getByLabelText("Amount"),
    screen.getByLabelText("Date"),
    screen.getByLabelText("Merchant"),
    screen.getByLabelText("Category"),
    screen.getByRole("button", { name: "Split" }),
    more,
  ];
  for (let index = 1; index < controls.length; index++)
    expect(
      controls[index - 1].compareDocumentPosition(controls[index]) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  for (const label of ["Kind", "Payment method", "Currency", "Notes", "Source", "Exact time"])
    expect(more.contains(screen.getByLabelText(label))).toBe(true);
  expect((screen.getByLabelText("Currency") as HTMLInputElement).value).toBe("EUR");
  expect(screen.getByLabelText("Amount").classList.contains("ui-money-input")).toBe(true);
  for (const label of ["Amount", "Date", "Currency"])
    expect((screen.getByLabelText(label) as HTMLInputElement).required).toBe(true);
  expect(form.textContent).not.toMatch(
    /Your draft stays only|Editing replaces|Every positive amount|Refund and reimbursement are separate|Business date uses/,
  );
  expect(form.querySelector(".category-control .category-refresh svg")).toBeTruthy();
  expect(form.querySelector(".transaction-form-actions")?.textContent).toBe("SaveDiscard");
});
test.each(["Kind", "Currency", "Notes", "Source"])(
  "hidden %s errors open More and retain linked focus",
  async (label) => {
    await mount();
    change("Amount", "0");
    if (label === "Kind") fireEvent.click(screen.getByLabelText("In"));
    else change(label, label === "Currency" ? "" : "\u0000");
    fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
    const summary = await screen.findByRole("alert", { name: "Review transaction" });
    expect(document.activeElement).toBe(summary);
    expect((screen.getByText("More").parentElement as HTMLDetailsElement).open).toBe(true);
    fireEvent.click(screen.getByRole("link", { name: new RegExp(`^${label}:`) }));
    expect(document.activeElement).toBe(screen.getByLabelText(label));
    expect(mutations()).toHaveLength(0);
  },
);
test("failed submit focuses linked summary and preserves fields; advanced invalid instant expands", async () => {
  await mount();
  change("Merchant", "Retained");
  change("Exact time", "2026-10-08T00:00:00");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  const summary = await screen.findByRole("alert", { name: "Review transaction" });
  expect(
    document.activeElement === summary &&
      summary.querySelector("a[href]") !== null &&
      mutations().length === 0,
  ).toBe(true);
  expect(
    (screen.getByLabelText("Merchant") as HTMLInputElement).value === "Retained" &&
      (screen.getByText("More").parentElement as HTMLDetailsElement).open,
  ).toBe(true);
});
test("create body errors link to a visible explanation and focusable target", async () => {
  await mount();
  change("Amount", "0");
  change("Notes", "x".repeat(70000));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  const summary = await screen.findByRole("alert", { name: "Review transaction" });
  const link = summary.querySelector<HTMLAnchorElement>('a[href$="-body"]')!;
  const target = document.getElementById(link.hash.slice(1))!;
  expect(target.textContent).toContain("Shorten the text before saving.");
  fireEvent.click(link);
  expect(document.activeElement).toBe(target);
  expect((screen.getByText("More").parentElement as HTMLDetailsElement).open).toBe(true);
  expect(mutations()).toHaveLength(0);
});
test("fresh edit metadata PATCH omits allocation set; equal save sends no request", async () => {
  await mount(id);
  expect((screen.getByLabelText("Exact time") as HTMLInputElement).value === time).toBe(true);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await act(async () => {});
  expect(mutations().length === 0).toBe(true);
  change("Notes", "Changed");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
  expect(JSON.stringify(mutations()[0][0].json) === '{"notes":"Changed"}').toBe(true);
});
test("stored precision displays trimmed while untouched and metadata-only saves preserve exact money", async () => {
  const loaded = {
    ...detail,
    amount: "54.7500",
    allocations: [{ category_id: id, amount: "54.7500" }],
  };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : loaded,
  );
  await mount(id);
  fireEvent.click(screen.getByRole("button", { name: "Split" }));
  const amount = screen.getByLabelText("Amount") as HTMLInputElement;
  const allocation = screen.getByLabelText("Allocation amount 1") as HTMLInputElement;
  expect(amount.value).toBe("54.75");
  expect(allocation.value).toBe("54.75");
  expect(parseDraftMoney(amount.value)).toEqual(parseDraftMoney(loaded.amount));
  fireEvent.focus(amount);
  fireEvent.blur(amount);
  fireEvent.focus(allocation);
  fireEvent.blur(allocation);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await act(async () => {});
  expect(mutations()).toHaveLength(0);
  expect(screen.queryByRole("button", { name: "Load latest saved version" })).toBeNull();
  change("Notes", "Metadata only");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations()).toHaveLength(1));
  expect(mutations()[0][0].json).toEqual({ notes: "Metadata only" });
  expect(loaded.amount).toBe("54.7500");
  expect(loaded.allocations[0].amount).toBe("54.7500");
});
test("Category refresh failure keeps draft and blocks positive submit until recovery", async () => {
  await mount();
  change("Amount", "1");
  change("Category", id);
  change("Notes", "Kept");
  control.request.mockImplementationOnce(async () => {
    throw new Error("private-sentinel");
  });
  fireEvent.click(screen.getByRole("button", { name: "Refresh categories" }));
  await act(async () => {});
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  expect(
    mutations().length === 0 &&
      (screen.getByLabelText("Notes") as HTMLTextAreaElement).value === "Kept",
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Retry categories" }));
  await act(async () => {});
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
});
test("direction change preserves both counterparty values and reports incompatible kind", async () => {
  await mount();
  change("Merchant", "Merchant kept");
  change("Source", "Source kept");
  fireEvent.click(screen.getByLabelText("In"));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  expect(
    (screen.getByLabelText("Merchant") as HTMLInputElement).value === "Merchant kept" &&
      (screen.getByLabelText("Source") as HTMLInputElement).value === "Source kept" &&
      mutations().length === 0,
  ).toBe(true);
});
test("viewer cannot initialize a mutation form", async () => {
  control.state = {
    tag: "authenticated",
    pending: false,
    me: { ...me, ledgers: [{ ...me.ledgers[0], role: "viewer" }] },
  };
  render(
    <TransactionWorkspaceProvider>
      <TransactionForm />
    </TransactionWorkspaceProvider>,
  );
  await act(async () => {});
  expect(screen.queryByRole("form") === null && mutations().length === 0).toBe(true);
});
test("explicit latest load confirms dirty replacement and nullable clear sends null", async () => {
  await mount(id);
  change("Notes", "Unsaved");
  control.request.mockRejectedValueOnce(new ApiFailure("http", 409, "transaction_state_conflict"));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await act(async () => {});
  const load = screen.getByRole("button", { name: "Load latest saved version" });
  expect(load.closest(".ui-notice")).toBeTruthy();
  fireEvent.click(load);
  expect(
    screen.getByRole("dialog") !== null &&
      (screen.getByLabelText("Notes") as HTMLTextAreaElement).value === "Unsaved",
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect((screen.getByLabelText("Notes") as HTMLTextAreaElement).value === "Unsaved").toBe(true);
  change("Notes", "");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 2).toBe(true));
  expect(mutations()[1][0].json.notes === null).toBe(true);
});

test.each(["notes", "allocations", "ordinary"])(
  "pre-submit metadata PATCH omits unchanged historical content (case %#)",
  async (legacy) => {
    const categories = Array.from({ length: legacy === "allocations" ? 101 : 1 }, (_, n) => ({
      ...category,
      id: `00000000-0000-4000-8000-${String(n + 1).padStart(12, "0")}`,
    }));
    const loaded = {
      ...detail,
      notes: legacy === "notes" ? "x".repeat(70000) : "Notes",
      amount: legacy === "allocations" ? "1.0100" : "0.0100",
      allocations: categories.map((row) => ({ category_id: row.id, amount: "0.0100" })),
    };
    const original = JSON.stringify(loaded);
    control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
      options.path.includes("categories?")
        ? { categories }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : loaded,
    );
    await mount(id);
    if (legacy === "allocations") {
      change("Currency", "EUR");
      fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
      await act(async () => {});
      expect(
        mutations().length === 0 &&
          screen
            .getByRole("alert", { name: "Review transaction" })
            .textContent?.includes("100 splits"),
      ).toBe(true);
      change("Currency", "USD");
    }
    change("Merchant", "  Updated  ");
    fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
    await act(async () => {});
    expect(
      mutations().length === 1 &&
        mutations()[0][0].method === "PATCH" &&
        JSON.stringify(mutations()[0][0].json) === '{"merchant_display_name":"Updated"}',
    ).toBe(true);
    expect(JSON.stringify(loaded) === original).toBe(true);
  },
  20_000,
);

test("pre-submit legacy no-op does not send a PATCH or revalidate unchanged notes as new text", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : { ...detail, notes: "x".repeat(70000) },
  );
  await mount(id);
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await act(async () => {});
  expect(
    mutations().length === 0 && screen.getByRole("alert").textContent?.includes("No changes"),
  ).toBe(true);
});

test("pre-submit still rejects unchanged deficient classification and changed over-limit text", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : { ...detail, allocations: [{ category_id: id, amount: "0.5000" }] },
  );
  await mount(id);
  change("Merchant", "Updated");
  change("Notes", "x".repeat(4001));
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await act(async () => {});
  const summary = screen.getByRole("alert", { name: "Review transaction" });
  expect(
    document.activeElement === summary &&
      summary.textContent?.includes("Allocations") &&
      summary.textContent?.includes("Notes") &&
      mutations().length === 0,
  ).toBe(true);
});

test("entry retains primary Save in a glass action bar", async () => {
  await mount();
  const save = screen.getByRole("button", { name: "Save" });
  expect(save.classList.contains("ui-button-primary")).toBe(true);
  expect(save.closest(".transaction-form-actions")?.classList.contains("glass")).toBe(true);
});
test("edit keeps the saved items visible, read-only, and out of the PATCH", async () => {
  const item = {
    id: "00000000-0000-4000-8000-000000000021",
    item_order: 0,
    raw_description: "Synthetic eggs",
    quantity: null,
    unit_price: null,
    total_amount: "1.0000",
    category_id: id,
    user_confirmed: false,
  };
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("categories?")
      ? { categories: [category] }
      : options.path.includes("payment-methods?")
        ? { payment_methods: [] }
        : { ...detail, items: [item] },
  );
  await mount(id);
  const list = screen.getByRole("list", { name: "Transaction items" });
  expect(within(list).getByText("Synthetic eggs")).toBeTruthy();
  expect(within(list).queryAllByRole("combobox")).toHaveLength(0);
  change("Notes", "Changed");
  fireEvent.submit(screen.getByRole("form", { name: "Manual transaction" }));
  await vi.waitFor(() => expect(mutations().length === 1).toBe(true));
  expect(JSON.stringify(mutations()[0][0].json)).toBe('{"notes":"Changed"}');
});
