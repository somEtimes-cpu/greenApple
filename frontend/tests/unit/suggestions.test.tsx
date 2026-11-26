import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { TransactionSuggestions } from "../../features/transactions/suggestions";
import { SuggestionsSchema, getSuggestions } from "../../features/transactions/suggestions-api";
import type { WorkspaceScope } from "../../features/transactions/workspace";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import {
  claim,
  claimId,
  claimSummary,
  ledgerId,
  memberTransaction,
  paymentId,
} from "../reimbursement-fixtures";
import {
  expenseId,
  groupSuggestion,
  incoming,
  suggestionData,
  timestamp,
} from "../suggestions-fixtures";

const harness = vi.hoisted(() => ({
  request: vi.fn(),
  scope: null as unknown,
  listeners: new Set<() => void>(),
  reject: vi.fn(),
}));
const source = {
  getSnapshot: () => harness.scope as WorkspaceScope,
  subscribe: (listener: () => void) => {
    harness.listeners.add(listener);
    return () => {
      harness.listeners.delete(listener);
    };
  },
  reject: harness.reject,
};
vi.mock("../../app/auth-provider", () => ({ useAuth: () => ({ request: harness.request }) }));
vi.mock("../../features/transactions/workspace", () => ({ useWorkspaceScope: () => source }));
let data = suggestionData();
let handle: (options: ApiRequest<unknown>) => unknown | Promise<unknown>;
const changed = vi.fn(async () => {});
beforeEach(() => {
  harness.scope = {
    tag: "ready",
    epoch: 1,
    userId: "00000000-0000-4000-8000-000000000001",
    ledgerId,
    ledger: {
      id: ledgerId,
      name: "Synthetic",
      role: "owner",
      base_currency: "USD",
      timezone: "UTC",
    },
  };
  harness.request.mockReset();
  changed.mockClear();
  data = suggestionData();
  handle = (options) => {
    if (options.path.endsWith("/suggestions")) return data;
    if (options.path.endsWith("/dismiss")) {
      data = { refund: [], reimbursement_groups: [], forgotten_expenses: [] };
      return undefined;
    }
    if (options.path.endsWith("/relations")) {
      data = { refund: [], reimbursement_groups: [], forgotten_expenses: [] };
      return {
        id: claimId,
        from_transaction_id: paymentId,
        to_transaction_id: expenseId,
        relation_type: "refund_of",
        amount: (options.json as { amount: string }).amount,
        user_confirmed: true,
        created_at: timestamp,
      };
    }
    if (options.path.includes("/reimbursements?"))
      return { items: [claimSummary(claim())], next_cursor: null };
    return options.path.includes("/expenses/") ? claim() : { ...claim(), kind_warning: true };
  };
  harness.request.mockImplementation(async <T,>(options: ApiRequest<T>) =>
    options.schema.parse(await handle(options)),
  );
});
afterEach(() => {
  cleanup();
  harness.listeners.clear();
});
function view(transaction = incoming()) {
  return render(<TransactionSuggestions transaction={transaction} onChanged={changed} />);
}
test("quiet disclosure is expanded for strong hints and links an editable exact amount", async () => {
  view();
  await screen.findByRole("button", { name: "Link as refund" });
  expect(screen.getByText("Possible match").closest("details")?.open).toBe(true);
  expect(screen.getByText(/Same merchant\. Amount matches/)).toBeTruthy();
  expect((screen.getByLabelText("Amount to link") as HTMLInputElement).value).toBe("50.00");
  fireEvent.change(screen.getByLabelText("Amount to link"), { target: { value: "12.3456" } });
  fireEvent.click(screen.getByRole("button", { name: "Link as refund" }));
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Refund linked."));
  expect(
    harness.request.mock.calls.find(([options]) => options.method === "POST")?.[0].json,
  ).toEqual({ to_transaction_id: expenseId, relation_type: "refund_of", amount: "12.3456" });
  await waitFor(() => expect(screen.queryByText("Possible match")).toBeNull());
});
test("dismiss uses only dismissal endpoint and refreshes server state", async () => {
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Suggestion dismissed."));
  expect(harness.request.mock.calls.filter(([options]) => options.method)).toHaveLength(1);
  expect(harness.request.mock.calls.find(([options]) => options.method)?.[0].json).toEqual({
    kind: "refund",
    candidate_id: expenseId,
  });
});
test("low score is collapsed and viewers have no write controls", async () => {
  data.refund[0].score = "0.35";
  (harness.scope as Extract<WorkspaceScope, { tag: "ready" }>).ledger.role = "viewer";
  view();
  await screen.findByText("Possible match");
  expect(screen.getByText("Possible match").closest("details")?.open).toBe(false);
  expect(screen.queryByRole("button", { name: "Dismiss" })).toBeNull();
});
test("no suggestions request or section on outflows, voids or transfers", () => {
  const rendered = view(memberTransaction());
  expect(harness.request).not.toHaveBeenCalled();
  rendered.rerender(
    <TransactionSuggestions
      transaction={{ ...incoming(), status: "voided" }}
      onChanged={changed}
    />,
  );
  rendered.rerender(
    <TransactionSuggestions
      transaction={{ ...incoming(), transaction_kind: "transfer" }}
      onChanged={changed}
    />,
  );
  expect(harness.request).not.toHaveBeenCalled();
  expect(screen.queryByText("Possible match")).toBeNull();
});
test("invalid money never leaves the browser", async () => {
  view();
  await screen.findByRole("button", { name: "Link as refund" });
  for (const value of ["0", "1.00001", "-1"]) {
    fireEvent.change(screen.getByLabelText("Amount to link"), { target: { value } });
    fireEvent.click(screen.getByRole("button", { name: "Link as refund" }));
  }
  expect(screen.getByText(/Enter an amount above zero/)).toBeTruthy();
  expect(harness.request.mock.calls.some(([options]) => options.method)).toBe(false);
});
test("claim payment accepts through existing member API", async () => {
  data = { refund: [], forgotten_expenses: [], reimbursement_groups: [groupSuggestion()] };
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Add to claim Chicago trip" }));
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Payment added to claim."));
  expect(
    harness.request.mock.calls.find(([options]) => options.method === "PUT")?.[0],
  ).toMatchObject({
    path: `/api/v1/ledgers/${ledgerId}/reimbursements/${claimId}/payments/${paymentId}`,
    json: { applied_amount: "50.0000" },
  });
});
test("uncertain write blocks replay until refreshed", async () => {
  const usual = handle;
  handle = (options) => {
    if (options.method) throw new ApiFailure("unavailable");
    return usual(options);
  };
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Link as refund" }));
  await screen.findByRole("alert");
  expect(
    (screen.getByRole("button", { name: "Link as refund" }) as HTMLButtonElement).disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Check latest matches" }));
  await waitFor(() =>
    expect(
      (screen.getByRole("button", { name: "Link as refund" }) as HTMLButtonElement).disabled,
    ).toBe(false),
  );
});
test("whole five-expense set stays visible within one suggestion", async () => {
  const template = data.refund[0];
  data = {
    refund: [],
    reimbursement_groups: [],
    forgotten_expenses: Array.from({ length: 5 }, (_, i) => ({
      ...template,
      candidate_id: `00000000-0000-4000-8000-00000000020${i}`,
      reasons: ["usual_reimbursable_merchant", "expenses_total"] as typeof template.reasons,
      counterpart: {
        ...template.counterpart,
        id: `00000000-0000-4000-8000-00000000020${i}`,
        amount: "10.0000",
        merchant_display_name: `Expense ${i}`,
      },
    })),
  };
  const usual = handle;
  handle = (options) => {
    if (options.method === "PUT")
      data = { refund: [], reimbursement_groups: [], forgotten_expenses: [] };
    return usual(options);
  };
  view();
  await screen.findByRole("button", { name: "Dismiss Expense 4" });
  fireEvent.click(screen.getByRole("button", { name: "Choose an open claim" }));
  await screen.findByLabelText("Claim");
  fireEvent.change(screen.getByLabelText("Claim"), { target: { value: claimId } });
  expect(screen.getAllByRole("button", { name: "Add to claim Chicago trip" })).toHaveLength(1);
  fireEvent.click(screen.getAllByRole("button", { name: "Add to claim Chicago trip" })[0]);
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Expenses added to claim."));
  expect(harness.request.mock.calls.filter(([options]) => options.method === "PUT")).toHaveLength(
    5,
  );
  expect(
    harness.request.mock.calls.find(([options]) => options.method === "PUT")?.[0].json,
  ).toEqual({ reimbursable_amount: "10.0000", claim_status: "planned" });
});
test("late results cannot survive a ledger change", async () => {
  let resolve!: (value: unknown) => void;
  handle = () =>
    new Promise((done) => {
      resolve = done;
    });
  view();
  await waitFor(() => expect(harness.request).toHaveBeenCalled());
  act(() => {
    harness.scope = { tag: "closed" };
    harness.listeners.forEach((listener) => listener());
  });
  await act(async () => resolve(suggestionData()));
  expect(screen.queryByText("Possible match")).toBeNull();
});
test("payload boundary rejects wrong counterpart, currency and unbounded lists", async () => {
  expect(
    SuggestionsSchema.safeParse({ ...data, refund: [{ ...data.refund[0], candidate_id: claimId }] })
      .success,
  ).toBe(false);
  expect(
    SuggestionsSchema.safeParse({ ...data, refund: Array(4).fill(data.refund[0]) }).success,
  ).toBe(false);
  await expect(
    getSuggestions(async () => suggestionData() as never, ledgerId, paymentId, "EUR"),
  ).rejects.toBeInstanceOf(ApiFailure);
});

test("partially added expense sets report progress and retry only unconfirmed rows", async () => {
  const template = data.refund[0];
  data = {
    refund: [],
    reimbursement_groups: [],
    forgotten_expenses: [
      template,
      {
        ...template,
        candidate_id: claimId,
        counterpart: {
          ...template.counterpart,
          id: claimId,
          merchant_display_name: "Second expense",
        },
      },
    ],
  };
  const usual = handle;
  let writes = 0;
  handle = (options) => {
    if (options.method === "PUT") {
      writes += 1;
      if (writes === 2) throw new ApiFailure("http", 422, "invalid_reimbursement");
      data = { refund: [], reimbursement_groups: [], forgotten_expenses: [] };
      return claim();
    }
    return usual(options);
  };
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Choose an open claim" }));
  fireEvent.change(await screen.findByLabelText("Claim"), { target: { value: claimId } });
  fireEvent.click(screen.getByRole("button", { name: "Add to claim Chicago trip" }));
  await screen.findByText(
    "1 of 2 expenses confirmed added. Review the saved claim before continuing.",
  );
  expect(changed).not.toHaveBeenCalled();
  expect(screen.getByRole("link", { name: "Check saved claim" }).getAttribute("href")).toBe(
    `/reimbursements/${claimId}`,
  );
  fireEvent.click(screen.getByRole("button", { name: "Add remaining expenses to claim" }));
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Expenses added to claim."));
  expect(writes).toBe(3);
});

test("claim paging locks the selection and set action until the response arrives", async () => {
  const template = data.refund[0];
  data = { refund: [], reimbursement_groups: [], forgotten_expenses: [template] };
  const usual = handle;
  let pageReads = 0;
  let release!: (value: unknown) => void;
  handle = (options) => {
    if (options.path.includes("/reimbursements?")) {
      pageReads += 1;
      if (pageReads === 2)
        return new Promise((resolve) => {
          release = resolve;
        });
      return { items: [claimSummary(claim())], next_cursor: claimId };
    }
    return usual(options);
  };
  view();
  fireEvent.click(await screen.findByRole("button", { name: "Choose an open claim" }));
  fireEvent.change(await screen.findByLabelText("Claim"), { target: { value: claimId } });
  fireEvent.click(screen.getByRole("button", { name: "More open claims" }));
  expect((screen.getByLabelText("Claim") as HTMLSelectElement).disabled).toBe(true);
  expect(
    (screen.getByRole("button", { name: "Add to claim Chicago trip" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Choose an open claim" }));
  expect(pageReads).toBe(2);
  await act(async () => release({ items: [claimSummary(claim())], next_cursor: null }));
  fireEvent.change(screen.getByLabelText("Claim"), { target: { value: claimId } });
  fireEvent.click(screen.getByRole("button", { name: "Add to claim Chicago trip" }));
  await waitFor(() => expect(changed).toHaveBeenCalledWith("Expenses added to claim."));
});
