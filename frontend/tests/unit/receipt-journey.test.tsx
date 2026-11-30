import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { EvidenceView } from "../../features/evidence/evidence-view";
import { EvidenceProvider } from "../../features/evidence/provider";
import { ReceiptTrackScope } from "../../features/evidence/receipt-track";
import { DescribeIt } from "../../features/proposals/describe-it";
import { cancelReceiptMotion } from "../../features/evidence/receipt-motion";
import { TransactionMotionScope } from "../../features/transactions/motion-scope";
import { cancelHistoryMotion } from "../../features/transactions/history-motion";
import {
  bundle,
  list,
  ledger,
  uploaded,
  deferred,
  evidenceEnvironment,
  flush,
} from "./evidence-support";
import { fallback, proposalFixture, proposalId } from "../e2e/proposal-support";
import { springLinear, springSettle, springs } from "../../lib/motion";
import { ApiFailure } from "../../lib/api";
import { useEvidenceReviewCount } from "../../features/evidence/use-review-count";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
  push: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/evidence",
  useRouter: () => ({ push: control.push }),
}));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", async (actual) => ({
  ...(await actual<object>()),
  useWorkspaceScope: () => control.env.scope,
  useTransactionWorkspace: () => ({
    state: {
      ledger,
      refs: { categories: { tag: "ready", data: [fallback] }, methods: { tag: "ready", data: [] } },
    },
    refreshCategories: vi.fn(),
    refreshMethods: vi.fn(),
  }),
}));
const calls: {
  update: () => void | Promise<void>;
  finished: ReturnType<typeof deferred<void>>;
  before: string[];
  skipTransition: ReturnType<typeof vi.fn>;
}[] = [];
const names = () =>
  Array.from(
    document.querySelectorAll<HTMLElement>("[style]"),
    (element) => element.style.viewTransitionName,
  ).filter(Boolean);
const start = vi.fn((update: () => void | Promise<void>) => {
  const finished = deferred<void>();
  const skipTransition = vi.fn();
  calls.push({ update, finished, before: names(), skipTransition });
  return { ready: Promise.resolve(), finished: finished.promise, skipTransition };
});
const animate = vi.fn(() => ({ cancel: vi.fn() }));
beforeEach(() => {
  vi.useFakeTimers();
  control.env = evidenceEnvironment();
  control.push.mockReset();
  calls.length = 0;
  vi.stubGlobal("matchMedia", () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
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
  URL.createObjectURL = vi.fn(() => "blob:synthetic");
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  cleanup();
  cancelReceiptMotion();
  cancelHistoryMotion();
  Reflect.deleteProperty(document, "startViewTransition");
  Reflect.deleteProperty(Element.prototype, "animate");
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
async function commit() {
  const call = calls.at(-1)!;
  let committed: void | Promise<void>;
  await act(async () => {
    committed = call.update();
    await flush();
  });
  await act(async () => {
    await committed;
    call.finished.resolve();
    await flush();
  });
}
async function mount() {
  render(
    <>
      <ReceiptTrackScope />
      <EvidenceProvider>
        <EvidenceView />
      </EvidenceProvider>
    </>,
  );
  await act(flush);
}

test("capture header owns the single Upload files button and both native pickers stay hidden", async () => {
  await mount();
  const buttons = screen.getAllByRole("button", { name: "Upload files" });
  expect(buttons).toHaveLength(1);
  expect(buttons[0].closest(".receipt-capture-actions")).not.toBeNull();
  for (const [label, button] of [
    ["Receipt photo", "Take a photo"],
    ["Upload files", "Upload files"],
  ]) {
    const picker = screen.getByLabelText(label) as HTMLInputElement;
    expect(picker.closest("[hidden]")).not.toBeNull();
    const click = vi.spyOn(picker, "click");
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect(click).toHaveBeenCalledOnce();
  }
});

test.each(["Receipt photo", "Upload files"])(
  "%s grows its own card, polls stages and replaces the processing thumbnail without extra metadata reads",
  async (label) => {
    let uploadedNow = false;
    let status = "queued";
    control.env.request.mockImplementation(async (options) => {
      if (options.responseType) return options.schema.parse(new Blob(["synthetic"]));
      if (options.method === "POST") {
        uploadedNow = true;
        return options.schema.parse(uploaded);
      }
      if (options.path.includes("after_file_order"))
        return options.schema.parse({
          ...bundle,
          status,
          pending_proposal_id: status === "review_required" ? proposalId : null,
          files: [
            { ...bundle.files[0], state: status === "queued" ? "not_processed" : "processed" },
          ],
        });
      return options.schema.parse({
        ...list,
        items: uploadedNow
          ? [
              {
                ...list.items[0],
                status: "queued",
                first_file: { ...bundle.files[0], state: "not_processed" },
              },
            ]
          : [],
      });
    });
    await mount();
    fireEvent.change(screen.getByLabelText(label), {
      target: { files: [new File(["synthetic"], "synthetic.png", { type: "image/png" })] },
    });
    if (label === "Receipt photo") {
      await act(flush);
      expect(uploadedNow).toBe(false);
      fireEvent.click(screen.getByRole("button", { name: "Upload receipt" }));
    }
    await act(flush);
    expect(start).toHaveBeenCalledOnce();
    const origin = screen.getByRole("button", {
      name: label === "Receipt photo" ? "Take a photo" : "Upload files",
    });
    expect(origin.style.viewTransitionName).toBe(`receipt-${bundle.id}`);
    expect(document.querySelector("[data-receipt-id]")).toBeNull();
    await commit();
    expect(screen.getByRole("img", { name: "Reading the receipt" })).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Receipt files" })).toBeNull();
    status = "interpreting";
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await flush();
    });
    expect(screen.getByRole("img", { name: "Sorting the receipt" })).toBeTruthy();
    expect(animate).toHaveBeenLastCalledWith(
      [{ transform: `scaleX(${1 / 3})` }, { transform: `scaleX(${2 / 3})` }],
      { duration: springSettle(springs.gentle) * 1000, easing: springLinear(springs.gentle) },
    );
    expect(document.querySelector(".receipt-card img")?.getAttribute("src")).toBe("blob:synthetic");
    status = "review_required";
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
      await flush();
    });
    expect(screen.getByRole("img", { name: "Ready to check" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Check Synthetic evidence" })).toBeTruthy();
    expect(
      control.env.request.mock.calls.filter(
        ([options]) => !options.responseType && !options.path.endsWith("/counts"),
      ),
    ).toHaveLength(6);
    expect(control.env.request.mock.calls.filter(([options]) => options.responseType)).toHaveLength(
      1,
    );
    const count = control.env.request.mock.calls.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    expect(control.env.request).toHaveBeenCalledTimes(count);
    fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
    fireEvent.click(screen.getByRole("button", { name: "Back to receipts" }));
    await act(flush);
    expect(screen.getByRole("img", { name: "Ready to check" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Check Synthetic evidence" })).toBeTruthy();
    expect(document.querySelector(".receipt-card img")?.getAttribute("src")).toBe("blob:synthetic");
    // Opening the receipt reads its items once; no other metadata reads.
    const items = ([options]: (typeof control.env.request.mock.calls)[number]) =>
      options.path.endsWith("/items");
    expect(control.env.request.mock.calls.filter(items)).toHaveLength(1);
    expect(
      control.env.request.mock.calls.filter(
        (call) => !call[0].responseType && !call[0].path.endsWith("/counts") && !items(call),
      ),
    ).toHaveLength(6);
  },
);

test("card review closes to its existing trigger and reject removes only the presentation, retaining file access", async () => {
  const proposal = proposalFixture();
  control.env.request.mockImplementation(async (options) => {
    if (options.path.endsWith("/reject")) proposal.status = "rejected";
    if (options.path.includes("/proposals/")) return options.schema.parse(proposal);
    if (options.responseType) return options.schema.parse(new Blob(["synthetic"]));
    const pending = proposal.status === "pending" ? proposalId : null;
    if (options.path.includes("after_file_order"))
      return options.schema.parse({
        ...bundle,
        status: "review_required",
        pending_proposal_id: pending,
        files: [bundle.files[0]],
      });
    return options.schema.parse({
      ...list,
      items: [{ ...list.items[0], status: "review_required", pending_proposal_id: pending }],
    });
  });
  await mount();
  const button = screen.getByRole("button", { name: "Check Synthetic evidence" });
  button.focus();
  fireEvent.click(button);
  expect(calls[0].before).toContain(`receipt-${bundle.id}`);
  await commit();
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  await commit();
  expect(document.activeElement).toBe(button);
  fireEvent.click(button);
  await commit();
  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Reject proposal?" })).getByRole("button", {
      name: "Reject",
    }),
  );
  await act(flush);
  await commit();
  expect(document.querySelector("[data-receipt-id]")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "View files" }));
  expect(screen.getByRole("list", { name: "Receipt files" })).toBeTruthy();
  expect(
    control.env.request.mock.calls.filter(([options]) => options.path.includes("after_file_order")),
  ).toHaveLength(2);
  expect(
    control.env.request.mock.calls.filter(
      ([options]) => options.path.includes("/proposals/") && options.method !== "POST",
    ),
  ).toHaveLength(2);
});

test.each([
  { reduced: false, replay: false },
  { reduced: false, replay: true },
  { reduced: true, replay: false },
  { reduced: true, replay: true },
])(
  "reject settles once with a standalone notice, count refresh and card removal: %j",
  async ({ reduced, replay }) => {
    vi.stubGlobal("matchMedia", () => ({
      matches: reduced,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    let rejected = false;
    let writes = 0;
    control.env.request.mockImplementation(async (options) => {
      if (options.path.endsWith("/review-count"))
        return options.schema.parse({ count: rejected ? 0 : 1 });
      if (options.path.endsWith("/reject")) {
        writes++;
        rejected = true;
        if (replay && writes === 1) throw new ApiFailure("http", 503);
      }
      if (options.path.includes("/proposals/"))
        return options.schema.parse({
          ...proposalFixture(),
          status: rejected ? "rejected" : "pending",
        });
      if (options.responseType) return options.schema.parse(new Blob(["synthetic"]));
      const pending_proposal_id = rejected ? null : proposalId;
      if (options.path.includes("after_file_order"))
        return options.schema.parse({
          ...bundle,
          status: "review_required",
          pending_proposal_id,
          files: [bundle.files[0]],
        });
      return options.schema.parse({
        ...list,
        items: [{ ...list.items[0], status: "review_required", pending_proposal_id }],
      });
    });
    const count = renderHook(() => useEvidenceReviewCount("/evidence"));
    await mount();
    const workspace = document.querySelector(".evidence-workspace");
    const countReads = () =>
      control.env.request.mock.calls.filter(([options]) => options.path.endsWith("/review-count"))
        .length;
    expect(countReads()).toBe(1);
    expect(count.result.current).toBe(1);
    fireEvent.click(screen.getByRole("button", { name: "Check Synthetic evidence" }));
    if (!reduced) await commit();
    else await act(flush);
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));
    fireEvent.click(
      within(screen.getByRole("dialog", { name: "Reject proposal?" })).getByRole("button", {
        name: "Reject",
      }),
    );
    await act(flush);
    if (replay) {
      const retry = screen.getByRole("button", { name: "Retry rejection" }) as HTMLButtonElement;
      expect(countReads()).toBe(1);
      expect(retry.disabled).toBe(true);
      expect(document.querySelector("[data-receipt-id]")).not.toBeNull();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1000);
      });
      expect(retry.disabled).toBe(false);
      fireEvent.click(retry);
      await act(flush);
    }
    if (!reduced) {
      expect(countReads()).toBe(1);
      expect(calls.at(-1)!.before).toContain(`receipt-${bundle.id}`);
      await commit();
    }
    expect(countReads()).toBe(2);
    expect(count.result.current).toBe(0);
    expect(document.querySelector("[data-receipt-id]")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    const notice = screen.getByText("Draft rejected.", { exact: true });
    // Browser exact-text locators include descendant text, unlike Testing Library's direct-text matcher.
    expect(notice.textContent).toBe("Draft rejected.");
    expect(notice.closest('[role="status"]')).not.toBeNull();
    expect(notice.closest(".evidence-workspace")).toBe(workspace);
    expect(notice.closest("[hidden], dialog")).toBeNull();
    expect(writes).toBe(replay ? 2 : 1);
    expect(
      control.env.request.mock.calls.filter(([options]) =>
        options.path.includes("after_file_order"),
      ),
    ).toHaveLength(2);
    if (reduced) expect(start).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "View files" }));
    expect(screen.getByRole("list", { name: "Receipt files" })).toBeTruthy();
    expect(screen.getByText("Draft rejected.", { exact: true })).toBe(notice);
    expect(countReads()).toBe(2);
  },
);

test("text proposal waits for the composer snapshot and scope loss cancels it without showing the draft", async () => {
  const text = { ...proposalFixture(), origin: "natural_language", evidence_bundle_id: null };
  control.env.request.mockImplementation(async (options) => options.schema.parse(text));
  render(
    <>
      <ReceiptTrackScope />
      <DescribeIt />
    </>,
  );
  fireEvent.change(screen.getByLabelText("Quick add"), { target: { value: "Synthetic lunch" } });
  fireEvent.submit(screen.getByRole("form", { name: "Describe a transaction" }));
  await act(flush);
  expect(calls[0].before).toContain("receipt-draft");
  expect(screen.queryByRole("dialog")).toBeNull();
  act(() => control.env.change({ tag: "closed" }));
  await commit();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(document.body.textContent).not.toContain("Synthetic lunch");
  expect(calls[0].skipTransition).toHaveBeenCalled();
  expect(names()).toEqual([]);
  expect(control.env.request).toHaveBeenCalledOnce();
});

test.each(["all", "failed"] as const)(
  "accepted upload from %s remains a card with file recovery when its list refresh fails",
  async (filter) => {
    let accepted = false;
    control.env.request.mockImplementation(async (options) => {
      if (options.method === "POST") {
        accepted = true;
        return options.schema.parse(uploaded);
      }
      if (options.path.includes("after_file_order"))
        return options.schema.parse({ ...bundle, status: "failed", files: [] });
      if (accepted) throw new ApiFailure("unavailable", 503);
      return options.schema.parse({ items: [], next_cursor: null });
    });
    await mount();
    if (filter === "failed") {
      fireEvent.click(screen.getByRole("radio", { name: /^Failed/ }));
      await act(flush);
      expect(window.location.search).toBe("?state=failed");
    }
    fireEvent.change(screen.getByLabelText("Receipt photo"), {
      target: { files: [new File(["synthetic"], "synthetic.png", { type: "image/png" })] },
    });
    await act(flush);
    fireEvent.click(screen.getByRole("button", { name: "Upload receipt" }));
    await act(flush);
    await commit();
    expect((screen.getByRole("radio", { name: /^All/ }) as HTMLInputElement).checked).toBe(true);
    if (filter === "failed") expect(window.location.search).toBe("");
    expect(screen.getByText("Couldn’t load receipts.")).toBeTruthy();
    expect(screen.getByText("Failed", { exact: true })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open Synthetic evidence" }));
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
    expect(screen.getByText("No files in this receipt.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Back to receipts" }));
    await act(flush);
    expect(screen.getByRole("button", { name: "Open Synthetic evidence" })).toBeTruthy();
    expect(screen.getByText("Failed", { exact: true })).toBeTruthy();
    expect(screen.getByText("Couldn’t load receipts.")).toBeTruthy();
    const items = control.env.request.mock.calls.filter(([options]) =>
      options.path.endsWith("/items"),
    );
    expect(items).toHaveLength(1);
    expect(
      control.env.request.mock.calls.filter(
        ([options]) => !options.path.endsWith("/counts") && !options.path.endsWith("/items"),
      ),
    ).toHaveLength(filter === "all" ? 4 : 6);
  },
);

test.each([false, true])(
  "confirmed review preserves edited snapshot; scope loss=%s fences delayed navigation",
  async (loseScope) => {
    const proposal = { ...proposalFixture(), origin: "natural_language", evidence_bundle_id: null };
    const transaction = {
      id: proposal.id,
      direction: "outflow",
      transaction_kind: "purchase",
      amount: "54.7525",
      currency: "USD",
      occurred_on: "2026-10-18",
      occurred_at: null,
      merchant_display_name: "Edited merchant",
      source_name: null,
      payment_method_id: null,
      notes: null,
      status: "confirmed",
      created_at: proposal.created_at,
      updated_at: proposal.created_at,
      allocations: [{ category_id: fallback.id, amount: "54.7525" }],
    };
    control.env.request.mockImplementation(async (options) =>
      options.schema.parse(options.path.endsWith("/accept") ? transaction : proposal),
    );
    control.push.mockImplementation(() => {
      const destination = document.createElement("section");
      destination.dataset.transactionSurface = transaction.id;
      destination.dataset.transitionReady = "true";
      document.body.append(destination);
    });
    render(
      <>
        <ReceiptTrackScope />
        <TransactionMotionScope />
        <DescribeIt />
      </>,
    );
    fireEvent.change(screen.getByLabelText("Quick add"), {
      target: { value: "Synthetic lunch" },
    });
    fireEvent.submit(screen.getByRole("form", { name: "Describe a transaction" }));
    await act(flush);
    await commit();
    fireEvent.change(screen.getByLabelText("Merchant"), { target: { value: "Edited merchant" } });
    fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
    await act(flush);
    expect(calls.at(-1)!.before).toContain(`transaction-${transaction.id}`);
    expect((screen.getByLabelText("Merchant") as HTMLInputElement).value).toBe("Edited merchant");
    expect(control.push).not.toHaveBeenCalled();
    if (loseScope) act(() => control.env.change({ tag: "closed" }));
    await commit();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.body.textContent).not.toContain("Edited merchant");
    expect(control.push).toHaveBeenCalledTimes(loseScope ? 0 : 1);
    if (!loseScope) expect(control.push).toHaveBeenCalledWith(`/transactions/${transaction.id}`);
    document.querySelector("[data-transaction-surface]")?.remove();
    expect(control.env.request).toHaveBeenCalledTimes(2);
  },
);
