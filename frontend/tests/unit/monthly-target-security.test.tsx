import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { StrictMode, useLayoutEffect } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { AuthProvider, useAuth } from "../../app/auth-provider";
import Home from "../../app/page";
import TransactionsLayout from "../../app/transactions/layout";
import ReportsLayout from "../../app/reports/layout";
import TargetsLayout from "../../app/targets/layout";
import { MonthlyReportProvider } from "../../features/reports/provider";
import { MonthlyReportView } from "../../features/reports/monthly-report";
import {
  TransactionWorkspaceProvider,
  useTransactionWorkspace,
  useWorkspaceScope,
} from "../../features/transactions/workspace";
import { MonthlyTargetProvider, useMonthlyTarget } from "../../features/targets/provider";
import { MonthlyTargetsView } from "../../features/targets/monthly-targets";
import { closedTargetState } from "../../features/targets/controller";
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
const navigation = vi.hoisted(() => ({ pathname: "/targets", push: vi.fn(), replace: vi.fn() }));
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
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => navigation.pathname,
  useRouter: () => navigation,
}));
const id = "00000000-0000-4000-8000-000000000001";
const targetId = "00000000-0000-4000-8000-000000000002";
const time = "2026-09-01T00:00:00.000000Z";
const ledger = {
  id,
  name: "Synthetic ledger",
  role: "owner" as const,
  base_currency: "USD",
  timezone: "UTC",
};
const me: MeResponse = { user: { id, email: null, display_name: null }, ledgers: [ledger] };
const record = {
  id: targetId,
  month: "2026-09",
  currency: "USD",
  target_amount: "0.0000",
  notes: null as string | null,
  created_at: time,
  updated_at: time,
};
const browserStorage = (globalThis as unknown as { jsdom: { window: Window } }).jsdom.window
  .localStorage;
let profile: MeResponse;
let target!: ReturnType<typeof useMonthlyTarget>;
let workspace!: ReturnType<typeof useTransactionWorkspace>;
let scope!: ReturnType<typeof useWorkspaceScope>;
let auth!: ReturnType<typeof useAuth>;
let stored: typeof record | null;
let outcomes: (Response | Error)[];
let pending: Promise<Response> | null;
let failFinancial: boolean;
let credential: { accessToken: string; principal: string; revision: number; expiresAt: number };
const disposers: (() => void)[] = [];
const flush = async () => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
};
function Probe() {
  const currentTarget = useMonthlyTarget();
  const currentWorkspace = useTransactionWorkspace();
  const currentScope = useWorkspaceScope();
  const identity = useAuth();
  useLayoutEffect(() => {
    target = currentTarget;
    workspace = currentWorkspace;
    scope = currentScope;
    auth = identity;
  });
  return null;
}
function tree(home = false) {
  return (
    <AuthProvider>
      <TransactionWorkspaceProvider>
        <MonthlyReportProvider>
          <MonthlyTargetProvider>
            <Probe />
            {home ? (
              <Home />
            ) : navigation.pathname === "/targets" ? (
              <TargetsLayout>
                <MonthlyTargetsView />
              </TargetsLayout>
            ) : navigation.pathname === "/reports" ? (
              <ReportsLayout>
                <MonthlyReportView />
              </ReportsLayout>
            ) : (
              <TransactionsLayout>
                <p>Financial entry</p>
              </TransactionsLayout>
            )}
          </MonthlyTargetProvider>
        </MonthlyReportProvider>
      </TransactionWorkspaceProvider>
    </AuthProvider>
  );
}
async function mount() {
  const root = render(tree());
  await flush();
  return root;
}
function writes() {
  return vi
    .mocked(fetch)
    .mock.calls.filter(
      ([url, options]) => String(url).includes("monthly-targets") && options?.method !== "GET",
    );
}
function financialDraft() {
  act(() => {
    expect(workspace.beginCreate()).toBe(true);
  });
  const before = workspace.getSnapshot().draft!;
  act(() =>
    workspace.updateDraft({
      ...before,
      fields: { ...before.fields, amount: "1", notes: "Synthetic transaction draft" },
      rows: [{ key: "row", category_id: targetId, amount: "1.0000" }],
    }),
  );
  return workspace.getSnapshot().draft;
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-09-12T12:00:00Z"));
  vi.stubGlobal("localStorage", browserStorage);
  browserStorage.clear();
  window.sessionStorage.clear();
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  navigation.pathname = "/targets";
  provider.listeners.clear();
  for (const method of [
    provider.readCredential,
    provider.signIn,
    provider.refresh,
    provider.signOut,
    provider.dispose,
  ])
    method.mockReset();
  credential = {
    accessToken: "synthetic-target-only",
    principal: "A",
    revision: 1,
    expiresAt: Date.now() + 86_400_000,
  };
  provider.readCredential.mockImplementation(async () => credential);
  provider.signIn.mockImplementation(async () => credential);
  provider.refresh.mockImplementation(async () => credential);
  provider.signOut.mockResolvedValue(undefined);
  provider.dispose.mockResolvedValue(undefined);
  profile = structuredClone(me);
  stored = null;
  outcomes = [];
  pending = null;
  failFinancial = false;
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
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, options?: RequestInit) => {
      const url = new URL(String(input), "https://synthetic.invalid");
      if (url.pathname === "/api/v1/me") return Response.json(profile);
      if (url.pathname.endsWith("/categories"))
        return Response.json({
          categories: [
            {
              id: targetId,
              name: "Synthetic category",
              direction_scope: "both",
              is_system: false,
              is_active: true,
              sort_order: 1,
              created_at: time,
              updated_at: time,
            },
          ],
        });
      if (url.pathname.endsWith("/payment-methods")) return Response.json({ payment_methods: [] });
      if (url.pathname.includes("/monthly-targets")) {
        if (pending) {
          const wait = pending;
          pending = null;
          return wait;
        }
        if (outcomes.length) {
          const outcome = outcomes.shift()!;
          if (outcome instanceof Error) throw outcome;
          return outcome;
        }
        if (options?.method === "GET")
          return Response.json({
            month: url.searchParams.get("month"),
            currency: url.searchParams.get("currency"),
            target: stored,
          });
        if (options?.method === "DELETE") {
          stored = null;
          return Response.json({ cleared: true });
        }
        const body = JSON.parse(options?.body as string) as {
          target_amount?: string;
          notes?: string | null;
          month?: string;
          currency?: string;
        };
        const [whole, fraction = ""] = (body.target_amount ?? stored?.target_amount ?? "0").split(
          ".",
        );
        stored = {
          ...record,
          ...stored,
          ...body,
          target_amount: `${whole}.${fraction.padEnd(4, "0")}`,
        };
        return Response.json(stored);
      }
      if (url.pathname.endsWith("/reports/monthly"))
        return Response.json({
          month: url.searchParams.get("month"),
          transaction_count: "0",
          currencies: [],
        });
      if (url.pathname.endsWith("/evidence/bundles"))
        return Response.json({ items: [], next_cursor: null });
      if (url.pathname.endsWith("/transactions")) {
        if (options?.method === "POST" && failFinancial)
          throw new Error("Synthetic financial transport loss");
        return Response.json({ transactions: [], next_cursor: null });
      }
      throw new Error("Unexpected synthetic request");
    }),
  );
});
afterEach(() => {
  for (const dispose of disposers.splice(0)) dispose();
  cleanup();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.useRealTimers();
});

test("reference absence, required summary focus, zero, edit and clear confirmation are distinct", async () => {
  await mount();
  expect(screen.getByText("No target for September")).toBeTruthy();
  expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Apply selection" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Set target" }));
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  expect(document.activeElement).toBe(screen.getByRole("alert", { name: "Review reference" }));
  expect(writes()).toHaveLength(0);
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "0" } });
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  expect(screen.getByText("$0.00")).toBeTruthy();
  expect(screen.queryByText("No reference set")).toBeNull();
  expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "999999999999999.9999" } });
  fireEvent.change(screen.getByLabelText("Notes"), {
    target: { value: "<script>fictional</script>" },
  });
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  expect(screen.getByText("$999,999,999,999,999.9999")).toBeTruthy();
  expect(document.querySelector("script")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
  const clear = screen.getByRole("button", { name: "Clear reference" });
  clear.focus();
  fireEvent.click(clear);
  await flush();
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText(/transactions stay unchanged/)).toBeTruthy();
  expect(document.activeElement).toBe(within(dialog).getByRole("button", { name: "Cancel" }));
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(document.activeElement).toBe(clear);
  expect(writes()).toHaveLength(2);
  fireEvent.click(clear);
  await flush();
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", { name: "Clear reference" }),
  );
  await flush();
  expect(screen.getByText("No target for September")).toBeTruthy();
  expect(writes()).toHaveLength(3);
  expect(target.getSnapshot().draft?.amount).toBe("");
  expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
});
test("dirty selection Keep/Discard preserves the applied pair until explicit consent", async () => {
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Set target" }));
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "4" } });
  const before = target.getSnapshot().draft;
  fireEvent.change(screen.getByLabelText("Month"), { target: { value: "2026-10" } });
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "Keep editing" }));
  expect(target.getSnapshot().draft).toBe(before);
  fireEvent.keyDown(screen.getByLabelText("Month"), { key: "Enter" });
  await flush();
  fireEvent.click(
    screen.getByRole("button", { name: "Discard target draft and change selection" }),
  );
  await flush();
  expect(target.getSnapshot().applied?.month).toBe("2026-10");
  expect(target.getSnapshot().draft?.amount).toBe("");
  expect(writes()).toHaveLength(0);
});
test("uncertain writes render readback separately and require reviewed identity before a new save", async () => {
  await mount();
  outcomes.push(new Error("synthetic transport loss"));
  fireEvent.click(screen.getByRole("button", { name: "Set target" }));
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "1" } });
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  expect(target.getSnapshot().mutation.tag).toBe("uncertain");
  expect((screen.getByLabelText("Amount") as HTMLInputElement).disabled).toBe(true);
  expect(
    (screen.getByRole("button", { name: "Review and resume target draft" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  stored = record;
  fireEvent.click(screen.getByRole("button", { name: "Check saved reference" }));
  await flush();
  expect(screen.getByRole("region", { name: "Saved reference" }).textContent).toContain("$0.00");
  expect(writes()).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Review and resume target draft" }));
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "Use reviewed reference" }));
  await flush();
  expect(writes()).toHaveLength(1);
  expect((screen.getByLabelText("Amount") as HTMLInputElement).value).toBe("1");
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  expect(writes()).toHaveLength(2);
  expect(writes()[1][1]?.method).toBe("PATCH");
});
test("viewer can read a genuine zero and cannot render or dispatch mutation controls", async () => {
  profile = { ...me, ledgers: [{ ...ledger, role: "viewer" }] };
  stored = record;
  await mount();
  expect(screen.getByText("$0.00")).toBeTruthy();
  expect(screen.getByText(/Read-only membership/)).toBeTruthy();
  expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
  await act(async () => {
    target.updateDraft("amount", "10");
    await target.save();
    await target.clear();
  });
  expect(writes()).toHaveLength(0);
});
test("an absent readback offers no clear action and reviewed editing becomes an explicit create", async () => {
  stored = record;
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
  outcomes.push(new Error("Synthetic lost acknowledgement"));
  fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "1" } });
  fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
  await flush();
  stored = null;
  fireEvent.click(screen.getByRole("button", { name: "Check saved reference" }));
  await flush();
  expect(screen.queryByRole("button", { name: "Clear reference" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Review and resume target draft" }));
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "Use reviewed reference" }));
  await flush();
  expect(screen.getByRole("button", { name: "Set target" })).toBeTruthy();
  expect(writes()).toHaveLength(1);
});
test("target navigation preserves the actual financial draft and target draft across same-scope routes", async () => {
  navigation.pathname = "/transactions/new";
  const root = await mount();
  const financial = financialDraft();
  expect(financial).not.toBeNull();
  expect(
    screen.getAllByRole("link", { name: "Targets" }).map((link) => link.getAttribute("href")),
  ).toEqual(["/targets", "/targets"]);
  act(() => {
    navigation.pathname = "/targets";
    root.rerender(tree());
  });
  await flush();
  expect(workspace.getSnapshot().draft).toBe(financial);
  fireEvent.click(screen.getByRole("button", { name: "Set target" }));
  fireEvent.change(screen.getByLabelText("Notes"), {
    target: { value: "Synthetic retained target" },
  });
  const draft = target.getSnapshot().draft;
  act(() => {
    navigation.pathname = "/transactions/new";
    root.rerender(tree());
  });
  await flush();
  expect(target.getSnapshot().resource.tag).toBe("idle");
  expect(target.getSnapshot().draft).toBe(draft);
  act(() => {
    navigation.pathname = "/targets";
    root.rerender(tree());
  });
  await flush();
  fireEvent.click(screen.getByRole("button", { name: "Resume target draft" }));
  await flush();
  expect(target.getSnapshot().draft).toBe(draft);
  expect(workspace.getSnapshot().draft).toBe(financial);
  expect(writes()).toHaveLength(0);
  expect(browserStorage.getItem("Synthetic retained target")).toBeNull();
});
test("privacy closure purges before public workspace observers and logout cannot restore the target draft", async () => {
  await mount();
  act(() => target.updateDraft("notes", "Synthetic scoped draft"));
  let observed = false;
  disposers.push(
    scope.subscribe(() => {
      if (scope.getSnapshot().tag === "closed") {
        expect(target.getSnapshot()).toEqual(closedTargetState);
        observed = true;
      }
    }),
  );
  act(() => {
    window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true }));
  });
  expect(observed).toBe(true);
  expect(target.getSnapshot()).toEqual(closedTargetState);
  await act(async () => {
    await workspace.signOut();
  });
  expect(auth.getSnapshot().tag).toBe("unauthenticated");
  expect(target.getSnapshot()).toEqual(closedTargetState);
});
test("an actual uncertain financial save retains its draft and attempt through Targets, Reports and Transactions", async () => {
  navigation.pathname = "/transactions/new";
  const root = await mount();
  financialDraft();
  failFinancial = true;
  await act(async () => {
    await workspace.saveDraft();
  });
  expect(workspace.getSnapshot().save.tag).toBe("uncertain");
  const draft = workspace.getSnapshot().draft;
  const attempt = workspace.getSnapshot().save;
  for (const pathname of ["/targets", "/reports", "/transactions/new"]) {
    act(() => {
      navigation.pathname = pathname;
      root.rerender(tree());
    });
    await flush();
    expect(workspace.getSnapshot().draft).toBe(draft);
    expect(workspace.getSnapshot().save).toBe(attempt);
  }
  expect(
    vi
      .mocked(fetch)
      .mock.calls.filter(
        ([url, options]) => String(url).endsWith("/transactions") && options?.method === "POST",
      ),
  ).toHaveLength(1);
  expect(writes()).toHaveLength(0);
});
function newSession() {
  credential = { ...credential, principal: "B", revision: 2 };
  act(() => {
    for (const listener of provider.listeners)
      listener({
        event: "SIGNED_IN",
        principal: credential.principal,
        revision: credential.revision,
        usable: true,
      });
  });
}
test("same-ledger role rebootstrap purges the editor draft before rendering a viewer", async () => {
  await mount();
  act(() => {
    target.updateDraft("amount", "999.99");
    target.updateDraft("notes", "Synthetic editor-only draft");
  });
  profile = { ...me, ledgers: [{ ...ledger, role: "viewer" }] };
  newSession();
  expect(target.getSnapshot()).toEqual(closedTargetState);
  await flush();
  expect(target.getSnapshot().readOnly).toBe(true);
  expect(target.getSnapshot().submitted).toBeNull();
  expect(target.getSnapshot().draft?.amount).toBe("");
  expect(screen.queryByDisplayValue("Synthetic editor-only draft")).toBeNull();
  expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
});
test("a late denial from the prior account and ledger cannot close the new private scope", async () => {
  await mount();
  let release!: (value: Response) => void;
  pending = new Promise<Response>((resolve) => {
    release = resolve;
  });
  let old!: Promise<void>;
  act(() => {
    old = target.refresh();
  });
  await flush();
  const otherId = "00000000-0000-4000-8000-000000000009";
  profile = { user: { ...me.user, id: otherId }, ledgers: [{ ...ledger, id: otherId }] };
  newSession();
  await flush();
  const current = target.getSnapshot();
  expect(current.tag).toBe("ready");
  await act(async () => {
    release(
      Response.json(
        { error: { code: "insufficient_ledger_role", message: "fixed", details: {} } },
        { status: 403 },
      ),
    );
    await old;
  });
  expect(target.getSnapshot()).toBe(current);
  expect(workspace.getSnapshot().ledger?.id).toBe(otherId);
  expect(auth.getSnapshot()).toMatchObject({ tag: "authenticated", me: { user: { id: otherId } } });
});
test("beforeunload warns only for unsaved work; StrictMode SSR is neutral and teardown removes listeners", async () => {
  const html = renderToString(<StrictMode>{tree()}</StrictMode>);
  expect(vi.mocked(fetch)).not.toHaveBeenCalled();
  expect(html).not.toContain("Synthetic ledger");
  expect(html).not.toContain(targetId);
  const root = render(<StrictMode>{tree()}</StrictMode>);
  await flush();
  const clean = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(clean);
  expect(clean.defaultPrevented).toBe(false);
  act(() => target.updateDraft("notes", "Synthetic warning"));
  const dirty = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(dirty);
  expect(dirty.defaultPrevented).toBe(true);
  root.unmount();
  const gone = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(gone);
  expect(gone.defaultPrevented).toBe(false);
});
test("Home exposes responsive authenticated Targets links and hides it again on sign-out", async () => {
  navigation.pathname = "/";
  const root = render(tree(true));
  expect(screen.queryByRole("link", { name: "Targets" })).toBeNull();
  await flush();
  expect(
    screen.getAllByRole("link", { name: "Targets" }).map((link) => link.getAttribute("href")),
  ).toEqual(["/targets", "/targets", "/targets"]);
  await act(async () => {
    await workspace.signOut();
  });
  expect(screen.queryByRole("link", { name: "Targets" })).toBeNull();
  root.unmount();
});

test("target groups keep a quiet opener, primary inline submit and amount focus without report reads", async () => {
  const frames: FrameRequestCallback[] = [];
  vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => frames.push(callback));
  await mount();
  const selection = screen.getByRole("form", { name: "Target selection" });
  const saved = screen.getByRole("region", { name: "Saved reference" });
  expect(selection.classList.contains("target-group")).toBe(true);
  expect(saved.classList.contains("target-group")).toBe(true);
  expect(saved.classList.contains("target-unset")).toBe(true);
  expect(within(saved).getByText("No target for September").nextElementSibling?.textContent).toBe(
    "Set target",
  );
  const group = saved.closest(".target-card");
  expect(group).toBe(selection.closest(".target-card"));
  const opener = within(saved).getByRole("button", { name: "Set target" });
  expect(opener.classList.contains("ui-button-quiet")).toBe(true);
  opener.focus();
  fireEvent.click(opener);
  act(() => frames.splice(0).forEach((callback) => callback(0)));
  const editor = screen.getByRole("form", { name: "Reference editor" });
  expect(editor.classList.contains("target-group")).toBe(true);
  expect(editor.closest(".target-card")).toBe(group);
  expect(
    within(editor)
      .getByRole("button", { name: "Set target" })
      .classList.contains("ui-button-primary"),
  ).toBe(true);
  expect(document.activeElement).toBe(within(editor).getByLabelText("Amount", { exact: true }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(
    vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes("/reports/")),
  ).toHaveLength(0);
});

test.each([
  ["0.0000", "$0.00"],
  ["999999999999999.9999", "$999,999,999,999,999.9999"],
])(
  "saved grouped reference preserves exact %s and the named edit action",
  async (amount, formatted) => {
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
      frames.push(callback),
    );
    stored = { ...record, target_amount: amount, notes: "Reference note" };
    await mount();
    const saved = screen.getByRole("region", { name: "Saved reference" });
    expect(saved.classList.contains("target-group")).toBe(true);
    expect(within(saved).getByText(formatted)).toBeTruthy();
    expect(within(saved).getByText("Reference note")).toBeTruthy();
    fireEvent.click(within(saved).getByRole("button", { name: "Edit target" }));
    act(() => frames.splice(0).forEach((callback) => callback(0)));
    const editor = screen.getByRole("form", { name: "Reference editor" });
    expect(document.activeElement).toBe(within(editor).getByLabelText("Amount", { exact: true }));
    expect(
      within(editor).getByRole("button", { name: "Save" }).classList.contains("ui-button-primary"),
    ).toBe(true);
  },
);

test("read-only target groups expose selection and exact reference without editor actions", async () => {
  profile = { ...me, ledgers: [{ ...ledger, role: "viewer" }] };
  stored = { ...record };
  await mount();
  expect(
    screen.getByRole("form", { name: "Target selection" }).classList.contains("target-group"),
  ).toBe(true);
  const saved = screen.getByRole("region", { name: "Saved reference" });
  expect(within(saved).getByText("$0.00")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Refresh reference" })).toBeTruthy();
  expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
  for (const name of ["Set target", "Edit target", "Clear reference", "Discard target draft"])
    expect(screen.queryByRole("button", { name })).toBeNull();
});

test.each([false, true])(
  "F5 target reveal is inert when closed and save rolls from the previous figure (reduce=%s)",
  async (reduced) => {
    vi.stubGlobal("matchMedia", () => ({ matches: reduced }));
    const animate = vi.fn().mockImplementation(() => ({ cancel: vi.fn() }));
    const transition = vi.fn((update: () => void) => {
      update();
      return { ready: Promise.resolve(), finished: Promise.resolve(), skipTransition: vi.fn() };
    });
    Object.defineProperty(document, "startViewTransition", {
      configurable: true,
      value: transition,
    });
    Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
    try {
      stored = { ...record, target_amount: "12.3400" };
      await mount();
      animate.mockClear();
      const reveal = document.querySelector(".target-reveal")!;
      expect(reveal).toBe(document.querySelector(".target-editor"));
      expect(reveal.parentElement).toBe(
        screen.getByRole("form", { name: "Target selection" }).parentElement,
      );
      expect(reveal.getAttribute("data-open")).toBe("false");
      expect(reveal.hasAttribute("inert")).toBe(true);
      expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
      await flush();
      expect(reveal.getAttribute("data-open")).toBe("true");
      expect(reveal.hasAttribute("inert")).toBe(false);
      fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "56.78" } });
      fireEvent.submit(screen.getByRole("form", { name: "Reference editor" }));
      await flush();
      expect(screen.getByRole("img", { name: "$56.78" })).toBeTruthy();
      expect(reveal.getAttribute("data-open")).toBe("false");
      expect(reveal.getAttribute("aria-hidden")).toBe("true");
      expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Monthly targets" }));
      if (reduced) expect(animate).not.toHaveBeenCalled();
      else
        expect(animate.mock.calls[0]?.[0]).toEqual([
          { transform: "translateY(-10%)" },
          { transform: "translateY(-50%)" },
        ]);
      fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
      fireEvent.click(screen.getByRole("button", { name: "Discard target draft" }));
      await flush();
      expect(document.querySelector(".target-reveal")?.getAttribute("data-open")).toBe("false");
      expect(screen.queryByRole("form", { name: "Reference editor" })).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Edit target" }));
      fireEvent.click(screen.getByRole("button", { name: "Clear reference" }));
      fireEvent.click(
        within(screen.getByRole("dialog")).getByRole("button", { name: "Clear reference" }),
      );
      await flush();
      expect(document.querySelector(".target-unset")).not.toBeNull();
      expect(transition).toHaveBeenCalledTimes(reduced ? 0 : 1);
      expect(document.activeElement).toBe(screen.getByRole("heading", { name: "Monthly targets" }));
    } finally {
      cleanup();
      Reflect.deleteProperty(Element.prototype, "animate");
      Reflect.deleteProperty(document, "startViewTransition");
    }
  },
);
