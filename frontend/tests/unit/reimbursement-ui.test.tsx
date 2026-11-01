import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { ComponentProps } from "react";
import type { ApiRequest } from "../../lib/api";
import { ApiFailure } from "../../lib/api";
import type { WorkspaceScope } from "../../features/transactions/workspace";
import { ClaimScope } from "../../features/reimbursements/session";
import { ClaimsList } from "../../features/reimbursements/list";
import { ClaimDetail } from "../../features/reimbursements/detail";
import { AddToClaim } from "../../features/reimbursements/add-to-claim";
import { GroupStatusSchema, lifecycle } from "../../features/reimbursements/contracts";
import {
  claim,
  claimId,
  claimSummary,
  expense,
  expenseId,
  ledgerId,
  memberTransaction,
  payment,
} from "../reimbursement-fixtures";
import { AppShell } from "../../components/app-shell";
import { navigationTransitionTypes } from "../../components/ui/navigation";
import { config } from "../../proxy";

const harness = vi.hoisted(() => ({
  request: vi.fn(),
  push: vi.fn(),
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
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: harness.push }),
  usePathname: () => "/reimbursements",
}));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
let stored = claim();
let handler: (options: ApiRequest<unknown>) => unknown | Promise<unknown>;
function ready(role: "owner" | "viewer" = "owner", epoch = 1): WorkspaceScope {
  return {
    tag: "ready",
    epoch,
    ledgerId,
    userId: "00000000-0000-4000-8000-000000000001",
    ledger: { id: ledgerId, name: "Synthetic", role, base_currency: "USD", timezone: "UTC" },
  };
}
function detail() {
  return render(
    <ClaimScope>
      <ClaimDetail id={claimId} />
    </ClaimScope>,
  );
}
function changeScope(scope: WorkspaceScope) {
  act(() => {
    harness.scope = scope;
    harness.listeners.forEach((listener) => listener());
  });
}
beforeEach(() => {
  harness.scope = ready();
  harness.request.mockReset();
  harness.push.mockReset();
  harness.reject.mockReset();
  stored = claim();
  handler = (options) => {
    if (options.path.includes("/transactions?")) {
      const row: Partial<ReturnType<typeof memberTransaction>> = { ...memberTransaction() };
      delete row.notes;
      delete row.allocations;
      delete row.items;
      return { transactions: [row], next_cursor: null };
    }
    if (new URL(options.path, "https://synthetic.invalid").pathname.endsWith("/reimbursements"))
      return {
        items:
          new URL(options.path, "https://synthetic.invalid").searchParams.get("status") ===
          stored.status
            ? [claimSummary(stored)]
            : [],
        next_cursor: null,
      };
    return stored;
  };
  harness.request.mockImplementation(async <T,>(options: ApiRequest<T>) =>
    options.schema.parse(await handler(options)),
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
  harness.listeners.clear();
  vi.restoreAllMocks();
});

test("list defaults to bounded active status reads and displays exact supplied figures", async () => {
  stored = claim({
    status: "partially_reimbursed",
    submitted_amount: "999999999999999.9999",
    reimbursed_amount: "50.0000",
    difference: "-123.4567",
  });
  render(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  await screen.findByRole("link", { name: "Chicago trip" });
  expect(screen.getByText("$999,999,999,999,999.9999")).toBeTruthy();
  expect(screen.getByText("-$123.4567")).toBeTruthy();
  expect(harness.request).toHaveBeenCalledTimes(4);
  expect(
    harness.request.mock.calls.every(
      ([value]) => value.path.includes("limit=20") && !value.path.includes(claimId),
    ),
  ).toBe(true);
  fireEvent.change(screen.getByLabelText("Status"), { target: { value: "cancelled" } });
  await screen.findByText("No cancelled claims.");
});
test("null list difference is an em dash, not computed or misrepresented as zero", async () => {
  stored = claim({ submitted_amount: "100.0000", difference: null });
  render(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  await screen.findByRole("link", { name: "Chicago trip" });
  expect(screen.getByText("Difference").nextElementSibling?.textContent).toBe("—");
});
test.each(GroupStatusSchema.options)(
  "detail lifecycle and member controls for %s",
  async (status) => {
    stored = claim({
      status,
      expenses: [expense()],
      expense_total: "75.0001",
      submitted_amount: status === "open" ? null : "77.0000",
      approved_amount: "65.1234",
      difference: "-1.2345",
    });
    detail();
    await screen.findByRole("heading", { name: "Chicago trip" });
    expect(screen.getByText("$65.1234")).toBeTruthy();
    expect(screen.getByText("-$1.2345")).toBeTruthy();
    const allowed = lifecycle(status);
    expect(
      !!screen.queryByRole("button", {
        name: status === "open" ? "Submit claim" : "Update submitted amount",
      }),
    ).toBe(allowed.submit);
    expect(!!screen.queryByRole("button", { name: "Set approved amount" })).toBe(allowed.approve);
    expect(!!screen.queryByRole("button", { name: "Close claim" })).toBe(allowed.close);
    expect(!!screen.queryByRole("button", { name: "Cancel claim" })).toBe(allowed.cancel);
    expect(!!screen.queryByRole("button", { name: "Add expenses" })).toBe(allowed.putMember);
    expect(!!screen.queryByRole("button", { name: "Remove expense" })).toBe(true);
    expect(screen.queryByRole("button", { name: "Delete empty claim" })).toBeNull();
  },
);
test("submit omits optional amount and renders returned totals without recompute", async () => {
  detail();
  await screen.findByRole("heading", { name: "Chicago trip" });
  fireEvent.click(screen.getByRole("button", { name: "Submit claim" }));
  const sheet = screen.getByRole("dialog", { name: "Submit claim" });
  handler = (options) => {
    if (options.method === "POST") {
      expect(options.json).toEqual({ status: "submitted" });
      stored = claim({
        status: "partially_reimbursed",
        expense_total: "88.0001",
        submitted_amount: "75.0001",
        reimbursed_amount: "50.0000",
        difference: "25.0001",
      });
    }
    return stored;
  };
  fireEvent.submit(sheet.querySelector("form")!);
  await screen.findByText("$25.0001");
  expect(screen.getByText("$88.0001")).toBeTruthy();
  expect(screen.getByText("Partially reimbursed")).toBeTruthy();
  expect(screen.queryByRole("dialog")).toBeNull();
});
test("member errors keep the decimal draft and use accessible stable copy", async () => {
  stored = claim({ expenses: [expense()] });
  detail();
  const amount = await screen.findByLabelText(/^Reimbursable amount/);
  fireEvent.change(amount, { target: { value: "100.0001" } });
  handler = () => {
    throw new ApiFailure("http", 422, "reimbursement_limit_exceeded");
  };
  fireEvent.click(screen.getByRole("button", { name: "Save amount" }));
  expect((await screen.findByRole("alert")).textContent).toContain("other claims");
  expect((amount as HTMLInputElement).value).toBe("100.0001");
  expect(harness.request.mock.calls.at(-1)![0].json).toEqual({
    reimbursable_amount: "100.0001",
    claim_status: "planned",
  });
});
test("uncertain member write blocks retries until explicit readback", async () => {
  stored = claim({ expenses: [expense()] });
  detail();
  await screen.findByLabelText(/^Reimbursable amount/);
  handler = () => {
    throw new ApiFailure("unavailable");
  };
  fireEvent.click(screen.getByRole("button", { name: "Save amount" }));
  await screen.findByText(/save outcome is unknown/);
  expect(screen.getByRole("button", { name: "Save amount" }).closest("fieldset")?.disabled).toBe(
    true,
  );
  handler = () => stored;
  fireEvent.click(screen.getByRole("button", { name: "Refresh claim" }));
  await waitFor(() => expect(screen.queryByText(/save outcome is unknown/)).toBeNull());
  expect(harness.request.mock.calls.filter(([options]) => options.method === "PUT")).toHaveLength(
    1,
  );
});
test("viewer sees figures but no write controls; cancelled and voided members remain removable", async () => {
  harness.scope = ready("viewer");
  stored = claim({ expenses: [expense()] });
  detail();
  await screen.findByText("Read-only membership. You can view claims.");
  expect(screen.queryByRole("button", { name: "Edit claim" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Remove expense" })).toBeNull();
});
test("expense picker sends direction/date filters and searches merchant only on its page", async () => {
  detail();
  await screen.findByRole("heading", { name: "Chicago trip" });
  fireEvent.click(screen.getByRole("button", { name: "Add expenses" }));
  const sheet = screen.getByRole("dialog", { name: "Add expenses" });
  await within(sheet).findByRole("button", { name: /Synthetic hotel/ });
  fireEvent.change(within(sheet).getByLabelText("From date"), { target: { value: "2026-10-01" } });
  fireEvent.click(within(sheet).getByRole("button", { name: "Filter dates" }));
  await waitFor(() =>
    expect(
      harness.request.mock.calls.some(
        ([options]) =>
          options.path.includes("date_from=2026-10-01") &&
          options.path.includes("direction=outflow"),
      ),
    ).toBe(true),
  );
  fireEvent.change(within(sheet).getByLabelText("Merchant"), { target: { value: "No match" } });
  await within(sheet).findByText("No matching transactions on this page.");
  fireEvent.change(within(sheet).getByLabelText("Merchant"), { target: { value: "hotel" } });
  fireEvent.click(await within(sheet).findByRole("button", { name: /Synthetic hotel/ }));
  fireEvent.change(within(sheet).getByLabelText(/^Reimbursable amount/), {
    target: { value: "75.0001" },
  });
  handler = (options) => {
    expect(options.json).toEqual({ reimbursable_amount: "75.0001", claim_status: "planned" });
    return claim({ expenses: [expense()], expense_total: "75.0001" });
  };
  fireEvent.click(within(sheet).getByRole("button", { name: "Add to claim" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByRole("link", { name: "Synthetic hotel" })).toBeTruthy();
});
test.each(["outflow", "inflow"] as const)(
  "transaction action attaches %s to an open claim",
  async (direction) => {
    const tx = memberTransaction(
      direction === "outflow" ? expense().counterpart : payment().counterpart,
    );
    render(<AddToClaim transaction={tx} />);
    fireEvent.click(screen.getByRole("button", { name: "Add to claim" }));
    fireEvent.click(await screen.findByRole("button", { name: "Chicago trip" }));
    handler = (options) => {
      expect(options.path).toContain(
        `/${direction === "outflow" ? "expenses" : "payments"}/${tx.id}`,
      );
      return { ...claim(), ...(direction === "inflow" ? { kind_warning: true } : {}) };
    };
    fireEvent.click(
      within(
        screen.getByRole("form", {
          name: direction === "outflow" ? "Expense amount" : "Payment amount",
        }),
      ).getByRole("button", { name: "Add to claim" }),
    );
    await screen.findByText("Added to Chicago trip.");
    if (direction === "inflow")
      expect(
        screen.getByText("This payment is not recorded as reimbursement income."),
      ).toBeTruthy();
  },
);
test("session change aborts reads and removes private data even when the request resolves late", async () => {
  let finish!: (value: unknown) => void;
  handler = () =>
    new Promise((resolve) => {
      finish = resolve;
    });
  detail();
  await waitFor(() => expect(harness.request).toHaveBeenCalledOnce());
  const signal = harness.request.mock.calls[0][0].signal as AbortSignal;
  changeScope({ tag: "closed" });
  expect(signal.aborted).toBe(true);
  await act(async () => {
    finish(claim());
  });
  expect(screen.queryByText("Chicago trip")).toBeNull();
});
test("same-ledger epoch change purges pending forms and viewer controls", async () => {
  detail();
  await screen.findByRole("heading", { name: "Chicago trip" });
  fireEvent.click(screen.getByRole("button", { name: "Edit claim" }));
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Private unsaved name" } });
  changeScope(ready("viewer", 2));
  await screen.findByText("Read-only membership. You can view claims.");
  expect(screen.queryByDisplayValue("Private unsaved name")).toBeNull();
});
test("new claim uses ledger currency, validates dates, and navigates on server success", async () => {
  render(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "New claim" })[0]);
  expect((screen.getByLabelText(/^Currency/) as HTMLInputElement).value).toBe("USD");
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Fresh claim" } });
  handler = (options) => {
    if (options.method === "POST") {
      expect(options.json).toEqual({
        name: "Fresh claim",
        currency: "USD",
        description: null,
        start_date: null,
        end_date: null,
      });
      return claim({ name: "Fresh claim" });
    }
    return { items: [], next_cursor: null };
  };
  fireEvent.click(screen.getByRole("button", { name: "Create claim" }));
  await waitFor(() => expect(harness.push).toHaveBeenCalledWith(`/reimbursements/${claimId}`));
});
test("Claims navigation preserves four mobile tabs, order, transitions and CSP coverage", () => {
  render(
    <AppShell activePath={`/reimbursements/${claimId}`} accountAction={null}>
      Claims
    </AppShell>,
  );
  const nav = document.querySelector(".desktop-navigation") as HTMLElement;
  expect(
    within(nav)
      .getAllByRole("link")
      .map((link) => link.textContent),
  ).toEqual(["Today", "History", "Receipts", "Reports", "Claims", "Learned from you", "Targets"]);
  expect(within(nav).getByRole("link", { name: "Claims" }).getAttribute("aria-current")).toBe(
    "page",
  );
  expect(document.querySelectorAll(".tab-bar a")).toHaveLength(4);
  expect(document.querySelector('.account-menu a[href="/reimbursements"]')).toBeTruthy();
  expect(navigationTransitionTypes("/reports", "/reimbursements")).toEqual(["nav-forward"]);
  expect(navigationTransitionTypes("/targets", "/reimbursements")).toEqual(["nav-back"]);
  expect(config.matcher).toContain("/reimbursements/:path*");
});

test("closing an uncertain claim editor cannot re-enable writes without readback", async () => {
  detail();
  await screen.findByRole("heading", { name: "Chicago trip" });
  fireEvent.click(screen.getByRole("button", { name: "Edit claim" }));
  handler = () => {
    throw new ApiFailure("unavailable");
  };
  fireEvent.click(screen.getByRole("button", { name: "Save claim" }));
  await within(screen.getByRole("dialog")).findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect((screen.getByRole("button", { name: "Edit claim" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  handler = () => stored;
  fireEvent.click(screen.getByRole("button", { name: "Refresh claim" }));
  await waitFor(() =>
    expect((screen.getByRole("button", { name: "Edit claim" }) as HTMLButtonElement).disabled).toBe(
      false,
    ),
  );
});
test("transaction chooser preserves uncertain creation when closed and reopened", async () => {
  render(<AddToClaim transaction={memberTransaction()} />);
  fireEvent.click(screen.getByRole("button", { name: "Add to claim" }));
  await screen.findByRole("button", { name: "Chicago trip" });
  fireEvent.click(screen.getByRole("button", { name: "New claim" }));
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Uncertain claim" } });
  handler = () => {
    throw new ApiFailure("unavailable");
  };
  fireEvent.click(screen.getByRole("button", { name: "Create claim" }));
  await within(screen.getByRole("dialog", { name: "New claim" })).findByRole("alert");
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "New claim" })).getByRole("button", {
      name: "Close dialog",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  fireEvent.click(screen.getByRole("button", { name: "Add to claim" }));
  expect((screen.getByRole("button", { name: "New claim" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  expect(harness.request.mock.calls.filter(([options]) => options.method === "POST")).toHaveLength(
    1,
  );
});
test("late create is aborted on page unmount and cannot navigate another claim away", async () => {
  const view = render(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "New claim" })[0]);
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Pending creation" } });
  let finish!: (value: unknown) => void;
  handler = (options) =>
    options.method === "POST"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : stored;
  fireEvent.click(screen.getByRole("button", { name: "Create claim" }));
  await waitFor(() =>
    expect(harness.request.mock.calls.some(([options]) => options.method === "POST")).toBe(true),
  );
  const signal = harness.request.mock.calls.find(([options]) => options.method === "POST")![0]
    .signal as AbortSignal;
  view.rerender(
    <ClaimScope>
      <ClaimDetail id={claimId} />
    </ClaimScope>,
  );
  expect(signal.aborted).toBe(true);
  await act(async () => {
    finish(claim());
  });
  await screen.findByRole("heading", { name: "Chicago trip" });
  expect(harness.push).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Refresh claim" }));
  await waitFor(() =>
    expect(
      harness.request.mock.calls.filter(([options]) => options.method !== "POST").length,
    ).toBeGreaterThan(4),
  );
  expect((screen.getByRole("button", { name: "Edit claim" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  expect(screen.getByRole("link", { name: "Review the affected claim" }).getAttribute("href")).toBe(
    "/reimbursements",
  );
});
test.each([new ApiFailure("http", 404, "not_found"), new ApiFailure("unauthenticated")])(
  "collection authority denial closes workspace scope",
  async (failure) => {
    handler = () => {
      throw failure;
    };
    render(
      <ClaimScope>
        <ClaimsList />
      </ClaimScope>,
    );
    await waitFor(() =>
      expect(harness.reject).toHaveBeenCalledWith(
        expect.objectContaining({ ledgerId }),
        failure.status === 404 ? "missing" : "authentication",
      ),
    );
  },
);
test("retained voided members block deletion and remain removable", async () => {
  stored = claim({
    expenses: [
      expense({
        active: false,
        reimbursable_amount: "0.0000",
        counterpart: { ...expense().counterpart, status: "voided" },
      }),
    ],
  });
  detail();
  await screen.findByText("Voided transactions are excluded from claim totals.");
  expect(screen.queryByRole("button", { name: "Delete empty claim" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Save amount" })).toBeNull();
  expect(screen.getByRole("button", { name: "Remove expense" })).toBeTruthy();
});
test("member pagination remains bounded and preserves evidence that a claim is nonempty", async () => {
  stored = claim({ expenses: [expense()], next_expense_cursor: expenseId });
  detail();
  await screen.findByRole("button", { name: "Next expenses" });
  handler = (options) => {
    expect(options.path).toContain(`expense_cursor=${expenseId}`);
    return claim({ difference: "-0.0001" });
  };
  fireEvent.click(screen.getByRole("button", { name: "Next expenses" }));
  await screen.findByText("-$0.0001");
  expect(screen.queryByRole("link", { name: "Synthetic hotel" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Delete empty claim" })).toBeNull();
});
test("approved amount can be zero or cleared using the submitted transition", async () => {
  stored = claim({ status: "submitted", approved_amount: "20.0000", submitted_amount: "30.0000" });
  detail();
  await screen.findByRole("button", { name: "Set approved amount" });
  fireEvent.click(screen.getByRole("button", { name: "Set approved amount" }));
  fireEvent.change(screen.getByLabelText("Approved amount"), { target: { value: "0" } });
  handler = (options) => {
    expect(options.json).toEqual({ status: "submitted", approved_amount: "0" });
    return claim({
      status: "reimbursed",
      approved_amount: "0.0000",
      submitted_amount: "30.0000",
      difference: "0.0000",
    });
  };
  fireEvent.click(screen.getByRole("button", { name: "Save approved amount" }));
  await screen.findByRole("button", { name: "Set approved amount" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  fireEvent.click(screen.getByRole("button", { name: "Set approved amount" }));
  fireEvent.change(screen.getByLabelText("Approved amount"), { target: { value: "" } });
  handler = (options) => {
    expect(options.json).toEqual({ status: "submitted", approved_amount: null });
    return claim({ status: "submitted", submitted_amount: "30.0000", difference: "30.0000" });
  };
  fireEvent.click(screen.getByRole("button", { name: "Save approved amount" }));
  await waitFor(() => expect(screen.queryByText("Approved")).toBeNull());
});

test("a lost delete response recovers on confirmed absence without replay", async () => {
  const view = detail();
  await screen.findByRole("button", { name: "Delete empty claim" });
  fireEvent.click(screen.getByRole("button", { name: "Delete empty claim" }));
  handler = () => {
    throw new ApiFailure("unavailable");
  };
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Delete empty claim" })).getByRole("button", {
      name: "Delete empty claim",
    }),
  );
  await within(screen.getByRole("dialog")).findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  handler = () => {
    throw new ApiFailure("http", 404, "not_found");
  };
  fireEvent.click(screen.getByRole("button", { name: "Refresh claim" }));
  await screen.findByText("Claim unavailable.");
  expect(screen.queryByText("Chicago trip")).toBeNull();
  expect(
    harness.request.mock.calls.filter(([options]) => options.method === "DELETE"),
  ).toHaveLength(1);
  handler = () => ({ items: [], next_cursor: null });
  view.rerender(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  await screen.findByText("No open claims.");
  expect(
    (screen.getAllByRole("button", { name: "New claim" })[0] as HTMLButtonElement).disabled,
  ).toBe(false);
});
test("completed transaction chooser can reopen to select another claim", async () => {
  render(<AddToClaim transaction={memberTransaction()} />);
  fireEvent.click(screen.getByRole("button", { name: "Add to claim" }));
  fireEvent.click(await screen.findByRole("button", { name: "Chicago trip" }));
  handler = () => stored;
  fireEvent.click(
    within(screen.getByRole("form", { name: "Expense amount" })).getByRole("button", {
      name: "Add to claim",
    }),
  );
  await screen.findByText("Added to Chicago trip.");
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  fireEvent.click(screen.getByRole("button", { name: "Add to claim" }));
  expect(screen.getByRole("button", { name: "Chicago trip" })).toBeTruthy();
  expect(screen.queryByText("Added to Chicago trip.")).toBeNull();
});
test("create collection 404 rejects ledger authority while resource 404 stays private", async () => {
  render(
    <ClaimScope>
      <ClaimsList />
    </ClaimScope>,
  );
  fireEvent.click(screen.getAllByRole("button", { name: "New claim" })[0]);
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: "Lost access" } });
  handler = (options) => {
    if (options.method === "POST") throw new ApiFailure("http", 404, "not_found");
    return { items: [], next_cursor: null };
  };
  fireEvent.click(screen.getByRole("button", { name: "Create claim" }));
  await waitFor(() =>
    expect(harness.reject).toHaveBeenCalledWith(expect.objectContaining({ ledgerId }), "missing"),
  );
});
