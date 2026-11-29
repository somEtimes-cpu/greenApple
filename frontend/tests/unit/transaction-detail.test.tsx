import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";
import { TransactionDetailView } from "../../features/transactions/detail";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import { bundle, deferred, flush, list } from "./evidence-support";
const control = vi.hoisted(() => ({ request: vi.fn(), viewer: false, timezone: "UTC" }));
const id = "00000000-0000-4000-8000-000000000001";
const time = "2026-10-08T00:00:00.123456Z";
vi.mock("../../app/auth-provider", () => ({
  useAuth: () => {
    const state = {
      tag: "authenticated",
      pending: false,
      me: {
        user: { id, email: null, display_name: null },
        ledgers: [
          {
            id,
            name: "Ledger",
            role: control.viewer ? "viewer" : "owner",
            base_currency: "USD",
            timezone: control.timezone,
          },
        ],
      },
    };
    return {
      getSnapshot: () => state,
      observeState: (observer: (s: unknown) => void) => {
        observer(state);
        return () => {};
      },
      request: control.request,
      signOut: async () => {},
    };
  },
}));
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
  payment_method_id: id,
  status: "confirmed",
  notes: "<script>synthetic</script>\nTwo lines",
  allocations: [{ category_id: id, amount: "1.0000" }],
  created_at: time,
  updated_at: time,
};
const category = {
  id,
  name: "Current name",
  direction_scope: "both",
  is_system: false,
  is_active: false,
  sort_order: 0,
  created_at: time,
  updated_at: time,
};
beforeEach(() => {
  control.viewer = false;
  control.timezone = "UTC";
  control.request.mockReset();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("/evidence?")
      ? { items: [], next_cursor: null }
      : options.path.includes("categories?")
        ? { categories: [category] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : options.method === "POST"
            ? { ...detail, status: "voided" }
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
function mount() {
  render(
    <TransactionWorkspaceProvider>
      <TransactionDetailView transactionId={id} />
    </TransactionWorkspaceProvider>,
  );
}
test("actual Detail preserves instant, both counterparties, notes and historical unavailable references", async () => {
  mount();
  await screen.findByText(/Oct 8, 2026, 12:00 AM UTC/);
  await act(async () => {});
  expect(screen.getByText(/Oct 8, 2026, 12:00 AM UTC/).getAttribute("datetime")).toBe(time);
  expect(screen.queryByText(time)).toBeNull();
  expect(screen.queryByText("Exact time (UTC)")).toBeNull();
  expect(
    // The hero names the merchant of an outflow; the other party stays listed.
    screen.getByText("Merchant", { selector: ".detail-counterparty" }) !== null &&
      screen.queryByText("Merchant", { selector: "dd" }) === null &&
      screen.getByText("Source", { selector: "dd" }) !== null &&
      screen.getByText("Current name, Inactive") !== null &&
      screen.getByText("Payment method unavailable") !== null &&
      document.querySelector("script") === null &&
      screen.getByText(/Two lines/) !== null,
  ).toBe(true);
});
test("Cancel-first void is bodyless, latched, preserves values and renders returned voided state", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Void transaction" }));
  expect(document.activeElement === screen.getByRole("button", { name: "Cancel" })).toBe(true);
  fireEvent.click(screen.getByRole("dialog").querySelectorAll("button")[1]);
  await screen.findByText("Voided");
  const calls = control.request.mock.calls.filter(([options]) => options.method === "POST");
  expect(
    calls.length === 1 &&
      !Object.hasOwn(calls[0][0], "json") &&
      screen.queryByRole("link", { name: "Edit transaction" }) === null &&
      screen.getByText("Merchant", { selector: ".detail-counterparty" }) !== null,
  ).toBe(true);
});
test("uncertain void keeps readable detail and requires explicit latest read before another confirmation", async () => {
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Void transaction" }));
  control.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  fireEvent.click(screen.getByRole("dialog").querySelectorAll("button")[1]);
  await screen.findByText(/couldn’t confirm whether it was voided/);
  await act(async () => {});
  expect(
    (screen.getByRole("button", { name: "Void transaction" }) as HTMLButtonElement).disabled &&
      screen.getByText("Merchant", { selector: ".detail-counterparty" }) !== null,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Check latest saved version" }));
  await act(async () => {});
  expect(
    !(screen.getByRole("button", { name: "Void transaction" }) as HTMLButtonElement).disabled,
  ).toBe(true);
});
test("viewer can read deficient legacy allocations without edit or void controls", async () => {
  control.viewer = true;
  const allocations = Array.from({ length: 101 }, (_, index) => ({
    category_id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    amount: "1.0000",
  }));
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("/evidence?")
      ? { items: [], next_cursor: null }
      : options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : { ...detail, allocations },
  );
  mount();
  await screen.findByText(/category amounts don’t add up/);
  expect(
    screen.getAllByText("Category unavailable").length === 101 &&
      screen.queryByRole("button", { name: "Void transaction" }) === null &&
      screen.queryByRole("link", { name: "Edit transaction" }) === null,
  ).toBe(true);
});

test("date-only records omit local time rather than inventing an instant", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("/evidence?")
      ? { items: [], next_cursor: null }
      : options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : { ...detail, occurred_at: null },
  );
  mount();
  await screen.findByRole("link", { name: "Edit transaction" });
  expect(screen.queryByText("Local time")).toBeNull();
  expect(screen.queryByText("Confirmed")).toBeNull();
  expect(screen.getByText("$1.00", { selector: ".detail-hero .money" })).toBeTruthy();
});
test("detail omits unrecorded facts", async () => {
  control.request.mockImplementation(async (options: ApiRequest<unknown>) =>
    options.path.includes("/evidence?")
      ? { items: [], next_cursor: null }
      : options.path.includes("categories?")
        ? { categories: [] }
        : options.path.includes("payment-methods?")
          ? { payment_methods: [] }
          : { ...detail, source_name: null, payment_method_id: null, notes: null },
  );
  render(
    <TransactionWorkspaceProvider>
      <TransactionDetailView transactionId={id} onBack={() => {}} />
    </TransactionWorkspaceProvider>,
  );
  await screen.findByRole("link", { name: "Edit transaction" });
  expect(screen.queryByText("Not recorded")).toBeNull();
  for (const label of ["Source", "Payment method", "Notes"])
    expect(screen.queryByText(label, { selector: "dt" })).toBeNull();
  expect(screen.getAllByRole("heading", { name: "Transaction" })).toHaveLength(1);
});

test("exact time is presented in the ledger timezone across a date boundary", async () => {
  control.timezone = "America/Chicago";
  mount();
  const local = await screen.findByText(/Oct 7, 2026, 7:00 PM CDT/);
  expect(local.getAttribute("datetime")).toBe(time);
  expect(screen.queryByText(time)).toBeNull();
});

test("detail uses the Receipts heading, balanced chip and primary Edit without changing its name", async () => {
  mount();
  await screen.findByRole("heading", { name: "Receipts" });
  expect(screen.getByText("Balanced").classList.contains("ui-chip")).toBe(true);
  expect(
    screen.getByRole("link", { name: "Edit transaction" }).classList.contains("ui-button-primary"),
  ).toBe(true);
  expect(
    screen.getByRole("button", { name: "Void transaction" }).classList.contains("ui-button-danger"),
  ).toBe(true);
  expect(document.querySelector(".detail-hero .merchant-mark")?.getAttribute("aria-hidden")).toBe(
    "true",
  );
});

test("equal evidence-file objects preserve an intersecting detail thumbnail's pending load", async () => {
  const observers = new Map<Element, IntersectionObserverCallback>();
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private readonly callback: IntersectionObserverCallback) {}
      observe(element: Element) {
        observers.set(element, this.callback);
      }
      disconnect() {
        for (const [element, callback] of observers)
          if (callback === this.callback) observers.delete(element);
      }
    },
  );
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL = vi.fn(() => "blob:detail-evidence");
      static revokeObjectURL = vi.fn();
    },
  );
  const download = deferred<Blob>();
  const original = control.request.getMockImplementation()!;
  let signal: AbortSignal | undefined;
  const files: unknown[] = [];
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.responseType === "image") {
      signal = options.signal;
      return download.promise;
    }
    if (options.path.includes("/evidence?")) {
      const page = options.schema.parse({
        ...list,
        next_cursor: options.path.includes("cursor=") ? null : bundle.id,
      }) as typeof list;
      files.push(page.items[0].first_file);
      return page;
    }
    return original(options);
  });
  try {
    const view = render(
      <TransactionWorkspaceProvider>
        <TransactionDetailView transactionId={id} />
      </TransactionWorkspaceProvider>,
    );
    await screen.findByRole("button", { name: "View Synthetic evidence" });
    await act(flush);
    const section = screen.getByRole("region", { name: "Receipts" });
    const thumbnail = section.querySelector(".evidence-image")!;
    const observer = observers.get(thumbnail)!;
    await act(async () => {
      observer(
        [{ target: thumbnail, isIntersecting: true } as IntersectionObserverEntry],
        {} as IntersectionObserver,
      );
      await flush();
    });
    expect(signal?.aborted).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    await act(flush);
    view.rerender(
      <TransactionWorkspaceProvider>
        <TransactionDetailView transactionId={id} />
      </TransactionWorkspaceProvider>,
    );
    expect(files.at(-1)).toEqual(files[0]);
    expect(files.at(-1)).not.toBe(files[0]);
    expect(screen.getByRole("region", { name: "Receipts" })).toBe(section);
    expect(section.querySelector(".evidence-image")).toBe(thumbnail);
    await act(async () => {
      download.resolve(new Blob(["synthetic"], { type: "image/png" }));
      await flush();
    });
    expect(thumbnail.querySelector("img")?.getAttribute("src")).toBe("blob:detail-evidence");
    expect(signal?.aborted).toBe(false);
    expect(thumbnail.querySelector("img")?.getAttribute("loading")).toBe("lazy");
    expect(
      control.request.mock.calls.filter(([options]) => options.responseType === "image"),
    ).toHaveLength(1);
  } finally {
    cleanup();
    vi.unstubAllGlobals();
  }
});

const savedItem = {
  id,
  item_order: 0,
  raw_description: "Synthetic eggs",
  quantity: "1.0000",
  unit_price: null,
  total_amount: "0.1250",
  category_id: id,
  user_confirmed: false,
};
test("item edits optimistically show confirmation, PATCH exactly once and announce saved status", async () => {
  const original = control.request.getMockImplementation()!;
  const waiting = deferred<unknown>();
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.method === "PATCH") return waiting.promise;
    if (options.path.endsWith(`/transactions/${id}`)) return { ...detail, items: [savedItem] };
    return original(options);
  });
  mount();
  fireEvent.click(await screen.findByText("Items (1)"));
  fireEvent.click(screen.getByRole("button", { name: "Edit items" }));
  const select = screen.getByLabelText("Item 1: Synthetic eggs. Category") as HTMLSelectElement;
  fireEvent.change(select, { target: { value: "" } });
  expect(select.value).toBe("");
  expect(select.disabled).toBe(true);
  expect(screen.getByText("Confirmed")).toBeTruthy();
  expect(screen.getByText("Saving item…").getAttribute("role")).toBe("status");
  const writes = control.request.mock.calls.filter(([options]) => options.method === "PATCH");
  expect(writes).toHaveLength(1);
  expect(writes[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${id}/transactions/${id}/items/${id}`,
    json: { category_id: null },
  });
  await act(async () => {
    waiting.resolve({
      ...detail,
      items: [{ ...savedItem, category_id: null, user_confirmed: true }],
    });
    await flush();
  });
  expect(screen.getByText("Item saved.").getAttribute("role")).toBe("status");
  expect(select.disabled).toBe(false);
});
test.each([422, 409, 503])(
  "item failure %s rolls back the category and confirmation with an accessible error",
  async (status) => {
    const original = control.request.getMockImplementation()!;
    control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
      if (options.method === "PATCH") throw new ApiFailure("http", status);
      if (options.path.endsWith(`/transactions/${id}`)) return { ...detail, items: [savedItem] };
      return original(options);
    });
    mount();
    fireEvent.click(await screen.findByText("Items (1)"));
    fireEvent.click(screen.getByRole("button", { name: "Edit items" }));
    const select = screen.getByLabelText("Item 1: Synthetic eggs. Category") as HTMLSelectElement;
    fireEvent.change(select, { target: { value: "" } });
    await act(flush);
    expect(select.value).toBe(id);
    expect(screen.queryByText("Confirmed")).toBeNull();
    expect(screen.getByRole("alert").textContent).toContain("latest saved version");
    expect(select.disabled).toBe(status !== 422);
  },
);
test.each(["viewer", "voided"])("%s transaction items stay read-only", async (state) => {
  control.viewer = state === "viewer";
  const original = control.request.getMockImplementation()!;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.endsWith(`/transactions/${id}`))
      return { ...detail, status: state === "voided" ? "voided" : "confirmed", items: [savedItem] };
    return original(options);
  });
  mount();
  fireEvent.click(await screen.findByText("Items (1)"));
  expect((screen.getByRole("button", { name: "Edit items" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  expect(screen.queryByLabelText("Item 1: Synthetic eggs. Category")).toBeNull();
  expect(control.request.mock.calls.some(([options]) => options.method === "PATCH")).toBe(false);
});

test("dismissal notice persists through delayed refresh and later item edits keep focus", async () => {
  const original = control.request.getMockImplementation()!;
  const incoming = {
    ...detail,
    direction: "inflow",
    transaction_kind: "refund",
    items: [savedItem],
  };
  const refresh = deferred<typeof incoming>();
  let dismissed = false;
  control.request.mockImplementation(async (options: ApiRequest<unknown>) => {
    if (options.path.endsWith("/suggestions"))
      return {
        refund: dismissed
          ? []
          : [
              {
                candidate_id: id,
                score: "0.65",
                reasons: ["same_merchant"],
                counterpart: {
                  id,
                  merchant_display_name: "Merchant",
                  amount: "1.0000",
                  currency: "USD",
                  direction: "outflow",
                  occurred_on: "2026-10-07",
                },
              },
            ],
        reimbursement_groups: [],
        forgotten_expenses: [],
      };
    if (options.path.endsWith("/suggestions/dismiss")) {
      dismissed = true;
      return undefined;
    }
    if (options.method === "PATCH")
      return { ...incoming, items: [{ ...savedItem, category_id: null, user_confirmed: true }] };
    if (options.path.endsWith(`/transactions/${id}`)) return dismissed ? refresh.promise : incoming;
    return original(options);
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
  const notice = await screen.findByText("Suggestion dismissed.");
  expect(notice.getAttribute("role")).toBe("status");
  expect(notice.getAttribute("aria-live")).toBe("polite");
  expect(screen.getByText("Loading transaction…")).toBeTruthy();
  await act(async () => refresh.resolve(incoming));
  await waitFor(() => expect(screen.queryByText("Possible match")).toBeNull());
  expect(screen.getByText("Suggestion dismissed.")).toBe(notice);
  await waitFor(() => expect(document.activeElement).toBe(notice));
  fireEvent.click(screen.getByText("Items (1)"));
  fireEvent.click(screen.getByRole("button", { name: "Edit items" }));
  const select = screen.getByLabelText("Item 1: Synthetic eggs. Category");
  select.focus();
  fireEvent.change(select, { target: { value: "" } });
  await screen.findByText("Item saved.");
  expect(document.activeElement).toBe(select);
});
