import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiFailure, type ApiRequest } from "../../lib/api";
import type { WorkspaceScope } from "../../features/transactions/workspace";
import { LearnedScope } from "../../features/learned/session";
import LearnedPage from "../../app/learned/page";
import { config } from "../../proxy";
import {
  categories,
  categoryId,
  secondCategoryId,
  ledgerId,
  mapping,
  merchantId,
  newRuleId,
  profile,
  rule,
  ruleId,
} from "../learned-fixtures";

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
vi.mock("../../features/transactions/workspace", async (original) => ({
  ...(await original<object>()),
  useWorkspaceScope: () => source,
}));
let rules = [rule()];
let mappings = [mapping()];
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
function show() {
  return render(
    <LearnedScope>
      <LearnedPage />
    </LearnedScope>,
  );
}
function changeScope(scope: WorkspaceScope) {
  act(() => {
    harness.scope = scope;
    harness.listeners.forEach((listener) => listener());
  });
}
function normal(options: ApiRequest<unknown>) {
  const path = new URL(options.path, "https://synthetic.invalid").pathname;
  if (path.endsWith("/categories")) return { categories };
  if (path.includes("category-preferences")) {
    if (options.method === "DELETE") {
      rules = rules.filter((row) => !path.endsWith(row.id));
      return undefined;
    }
    if (options.method === "POST" || options.method === "PATCH") {
      const row = rule({
        id: options.method === "PATCH" ? path.split("/").at(-1) : newRuleId,
        source: "user",
        confidence: "1.0000",
        ...(options.json as object),
      });
      rules = [...rules.filter((item) => item.id !== row.id), row];
      return row;
    }
    return { preferences: rules, next_after: null };
  }
  if (path.includes("merchant-item-mappings")) {
    if (options.method === "DELETE") {
      mappings = [];
      return undefined;
    }
    return { items: mappings, next_cursor: null };
  }
  if (path.endsWith("category-profile")) return profile();
  return {
    items: [{ id: merchantId, name: "Synthetic pharmacy", transaction_count: 3 }],
    next_cursor: null,
  };
}
beforeEach(() => {
  harness.scope = ready();
  harness.request.mockReset();
  harness.reject.mockReset();
  rules = [rule()];
  mappings = [mapping()];
  handler = normal;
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
function writes() {
  return harness.request.mock.calls.filter(
    ([options]) => options.method && options.method !== "GET",
  );
}

test("three sections show rules, grouped items and an on-demand read-only profile", async () => {
  show();
  await screen.findByText("skincare");
  expect(screen.getByText("Learned", { exact: true })).toBeTruthy();
  expect(screen.getByText("Face cream", { exact: true })).toBeTruthy();
  expect(
    harness.request.mock.calls.some(([options]) => options.path.includes("category-profile")),
  ).toBe(false);
  fireEvent.click(await screen.findByRole("button", { name: /^Synthetic pharmacy/ }));
  await screen.findByText("66.666667%");
  expect(screen.getByRole("list", { name: "Synthetic pharmacy top categories" })).toBeTruthy();
  expect(writes()).toHaveLength(0);
  expect(config.matcher).toContain("/learned/:path*");
});
test("add user rule validates required accessible fields, saves, then edits its category", async () => {
  show();
  await screen.findByText("skincare");
  fireEvent.click(screen.getByRole("button", { name: "Add rule" }));
  let dialog = screen.getByRole("dialog", { name: "Add rule" });
  fireEvent.click(within(dialog).getByRole("button", { name: "Save rule" }));
  expect(writes()).toHaveLength(0);
  expect(document.activeElement).toBe(within(dialog).getByRole("textbox", { name: "Concept" }));
  fireEvent.change(within(dialog).getByRole("textbox", { name: "Concept" }), {
    target: { value: "coffee" },
  });
  fireEvent.change(within(dialog).getByRole("combobox", { name: "Category" }), {
    target: { value: categoryId },
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "Save rule" }));
  await screen.findByText("coffee");
  expect(writes()[0][0].json).toEqual({ concept_key: "coffee", preferred_category_id: categoryId });
  expect(screen.queryByRole("button", { name: "Edit category for skincare" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit category for coffee" }));
  dialog = screen.getByRole("dialog", { name: "Edit category" });
  expect(
    (within(dialog).getByRole("textbox", { name: "Concept" }) as HTMLInputElement).readOnly,
  ).toBe(true);
  fireEvent.change(within(dialog).getByRole("combobox", { name: "Category" }), {
    target: { value: secondCategoryId },
  });
  fireEvent.click(within(dialog).getByRole("button", { name: "Save rule" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(writes()[1][0]).toMatchObject({
    method: "PATCH",
    json: { concept_key: "coffee", preferred_category_id: secondCategoryId },
  });
});
test.each(["rule", "mapping"] as const)(
  "%s deletion confirms history safety, cancel sends nothing, success restores focus",
  async (kind) => {
    show();
    await screen.findByText("Face cream");
    const open = screen.getByRole("button", {
      name:
        kind === "rule"
          ? "Delete rule for skincare"
          : "Delete mapping for Face cream at Synthetic pharmacy",
    });
    open.focus();
    fireEvent.click(open);
    let dialog = screen.getByRole("dialog", { name: `Delete ${kind}?` });
    expect(within(dialog).getByText(/Past transactions are not changed/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(writes()).toHaveLength(0);
    expect(document.activeElement).toBe(open);
    fireEvent.click(open);
    dialog = screen.getByRole("dialog", { name: `Delete ${kind}?` });
    fireEvent.click(within(dialog).getByRole("button", { name: `Delete ${kind}` }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await screen.findByText(
      kind === "rule"
        ? "No rules yet. Add something you buy and the category it belongs in."
        : "Nothing yet. Items you confirm on a receipt show up here.",
    );
    expect(writes()).toHaveLength(1);
    expect(document.activeElement).toBe(
      screen.getByRole("heading", {
        name: kind === "rule" ? "Rules" : "Receipt items",
      }),
    );
  },
);
test("viewer sees all sections without write controls", async () => {
  harness.scope = ready("viewer");
  show();
  await screen.findByText("Face cream");
  expect(screen.queryByRole("button", { name: "Add rule" })).toBeNull();
  expect(screen.queryByRole("button", { name: /Delete|Edit category/ })).toBeNull();
});
test("uncertain deletion requires a successful refresh and never replays automatically", async () => {
  handler = (options) => {
    if (options.method === "DELETE") throw new ApiFailure("unavailable");
    return normal(options);
  };
  show();
  await screen.findByText("skincare");
  fireEvent.click(screen.getByRole("button", { name: "Delete rule for skincare" }));
  const dialog = screen.getByRole("dialog", { name: "Delete rule?" });
  const remove = within(dialog).getByRole("button", { name: "Delete rule" });
  fireEvent.click(remove);
  await within(dialog).findByRole("alert");
  expect((remove as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect((screen.getByRole("button", { name: "Add rule" }) as HTMLButtonElement).disabled).toBe(
    true,
  );
  fireEvent.click(screen.getByRole("button", { name: "Refresh rules" }));
  await waitFor(() =>
    expect((screen.getByRole("button", { name: "Add rule" }) as HTMLButtonElement).disabled).toBe(
      false,
    ),
  );
  expect(writes()).toHaveLength(1);
});
test("late scope reads are aborted and private state is purged", async () => {
  let finish!: (value: unknown) => void;
  handler = (options) =>
    options.path.includes("category-preferences")
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : normal(options);
  show();
  await screen.findByText("Face cream");
  const pending = harness.request.mock.calls.find(([options]) =>
    options.path.includes("category-preferences"),
  )![0];
  changeScope({ tag: "closed" });
  expect(pending.signal.aborted).toBe(true);
  await act(async () => finish({ preferences: [rule()], next_after: null }));
  expect(screen.queryByText("skincare")).toBeNull();
  expect(screen.queryByText("Face cream")).toBeNull();
});
test("pagination replaces the bounded page, and failure can be retried", async () => {
  let fail = true;
  handler = (options) => {
    if (options.path.includes("category-preferences")) {
      if (options.path.includes("after=")) {
        if (fail) throw new ApiFailure("unavailable");
        return { preferences: [rule({ id: newRuleId, concept_key: "coffee" })], next_after: null };
      }
      return { preferences: [rule()], next_after: ruleId };
    }
    return normal(options);
  };
  show();
  await screen.findByText("skincare");
  fireEvent.click(screen.getByRole("button", { name: "Next rules" }));
  await screen.findByRole("alert");
  expect(screen.queryByText("skincare")).toBeNull();
  fail = false;
  fireEvent.click(screen.getByRole("button", { name: "Refresh rules" }));
  await screen.findByText("coffee");
  expect(screen.queryByText("skincare")).toBeNull();
});

test("refresh aborts the superseded read and ignores its late response", async () => {
  const pending: { signal?: AbortSignal; finish: (value: unknown) => void }[] = [];
  handler = (options) =>
    options.path.includes("merchant-item-mappings")
      ? new Promise((finish) => pending.push({ signal: options.signal, finish }))
      : normal(options);
  show();
  await screen.findByText("skincare");
  expect(pending).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Refresh mappings" }));
  await waitFor(() => expect(pending).toHaveLength(2));
  expect(pending[0].signal?.aborted).toBe(true);
  await act(async () => pending[0].finish({ items: [mapping()], next_cursor: null }));
  expect(screen.queryByText("Face cream")).toBeNull();
  await act(async () =>
    pending[1].finish({
      items: [{ ...mapping(), descriptor_example: "Fresh item" }],
      next_cursor: null,
    }),
  );
  await screen.findByText("Fresh item");
});

test("late writes after leaving a scope cannot repopulate the next ledger", async () => {
  let finish!: (value: unknown) => void;
  handler = (options) =>
    options.method === "DELETE"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : normal(options);
  show();
  await screen.findByText("skincare");
  fireEvent.click(screen.getByRole("button", { name: "Delete rule for skincare" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Delete rule?" })).getByRole("button", {
      name: "Delete rule",
    }),
  );
  const pending = writes()[0][0];
  changeScope({ tag: "closed" });
  expect(pending.signal.aborted).toBe(true);
  await act(async () => finish(undefined));
  expect(screen.queryByText("Rule deleted. Past transactions stay as they are.")).toBeNull();
  expect(screen.queryByText("skincare")).toBeNull();
});
