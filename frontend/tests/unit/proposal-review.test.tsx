import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { EvidenceImage } from "../../features/evidence/evidence-view";
import { ProposalReview } from "../../features/proposals/proposal-review";
import { bundle, evidenceEnvironment, flush, deferred, ledger } from "./evidence-support";
import { fallback, proposalFixture } from "../e2e/proposal-support";
import { ApiFailure } from "../../lib/api";
import {
  purgeSavedTransaction,
  washSavedTransaction,
} from "../../features/transactions/saved-wash";
import { ProposalViewSchema } from "../../features/proposals/contracts";
const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
  push: vi.fn(),
  categories: { tag: "ready", data: [] } as unknown,
  loadImage: vi.fn(),
  releaseImage: vi.fn(),
  openBundle: vi.fn(),
}));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: control.push }) }));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", async (importActual) => ({
  ...(await importActual<object>()),
  useWorkspaceScope: () => control.env.scope,
  useTransactionWorkspace: () => ({
    state: {
      ledger,
      refs: { categories: control.categories, methods: { tag: "ready", data: [] } },
    },
    refreshCategories: vi.fn(),
    refreshMethods: vi.fn(),
  }),
}));
vi.mock("../../features/evidence/provider", () => ({
  useEvidence: () => ({
    state: { bundle: { tag: "ready", data: bundle }, images: {}, more: false },
    loadImage: control.loadImage,
    releaseImage: control.releaseImage,
    openBundle: control.openBundle,
  }),
}));
beforeEach(() => {
  control.env = evidenceEnvironment();
  control.env.request.mockResolvedValue(proposalFixture());
  control.categories = { tag: "ready", data: [fallback] };
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function () {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function () {
      this.open = false;
    },
  });
});

test("text review uses its create response without receipt reads and accepts exact money", async () => {
  const raw = proposalFixture();
  const proposal = ProposalViewSchema.parse({
    ...raw,
    origin: "natural_language",
    evidence_bundle_id: null,
  });
  const close = vi.fn();
  const settled = vi.fn();
  render(<ProposalReview proposal={proposal} onClose={close} onSettled={settled} />);
  await act(flush);
  expect(screen.getByRole("dialog", { name: "Review transaction" })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "Receipt preview" })).toBeNull();
  expect(control.env.request).not.toHaveBeenCalled();
  expect(control.openBundle).not.toHaveBeenCalled();
  expect(control.loadImage).not.toHaveBeenCalled();
  control.env.request.mockResolvedValue({
    id: proposal.id,
    direction: "outflow",
    transaction_kind: "purchase",
    amount: "54.7525",
    currency: "USD",
    occurred_on: "2026-10-18",
    occurred_at: null,
    merchant_display_name: "Synthetic grocer",
    source_name: null,
    payment_method_id: null,
    notes: null,
    status: "confirmed",
    created_at: proposal.created_at,
    updated_at: proposal.created_at,
    allocations: [{ category_id: fallback.id, amount: "54.7525" }],
  });
  fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
  await act(flush);
  expect(settled).toHaveBeenCalledWith("accepted");
  expect(control.push).toHaveBeenCalledWith(`/transactions/${proposal.id}`);
  expect(control.env.request.mock.lastCall![0].path).toMatch(/\/proposals\/[^/]+\/accept$/);
  const destination = document.createElement("div");
  washSavedTransaction(ledger.id, proposal.id, destination);
  expect(destination.classList.contains("transaction-saved-wash")).toBe(true);
});
afterEach(() => {
  cleanup();
  purgeSavedTransaction();
  vi.restoreAllMocks();
});
async function mount() {
  const close = vi.fn();
  const settled = vi.fn();
  const root = render(
    <ProposalReview
      bundle={{ ...bundle, pending_proposal_id: proposalFixture().id }}
      onClose={close}
      onSettled={settled}
      renderImage={(file) => <EvidenceImage key={file.id} file={file} variant="archival" eager />}
    />,
  );
  await act(flush);
  return { close, settled, ...root };
}
test("explicit review prefills shared form with hints, one eager archival image and dirty close confirmation", async () => {
  const { close } = await mount();
  expect(screen.getByRole("form", { name: "Proposal review" })).toBeTruthy();
  expect((screen.getByLabelText("Amount") as HTMLInputElement).value).toBe("54.7525");
  expect(screen.getByText("Unclassified is allowed; you can accept this allocation.")).toBeTruthy();
  expect(control.loadImage.mock.calls.filter(([, variant]) => variant === "archival")).toHaveLength(
    1,
  );
  fireEvent.change(screen.getByLabelText("Merchant"), { target: { value: "Correction" } });
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  await act(flush);
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));
  expect(close).not.toHaveBeenCalled();
  expect((screen.getByLabelText("Merchant") as HTMLInputElement).value).toBe("Correction");
});
test("reject cancellation sends nothing; confirmation settles without deleting evidence", async () => {
  const { close, settled } = await mount();
  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  const confirm = screen.getByRole("dialog", { name: "Reject proposal?" });
  fireEvent.click(within(confirm).getByRole("button", { name: "Cancel" }));
  expect(control.env.request).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Reject" }));
  control.env.request.mockResolvedValue({ ...proposalFixture(), status: "rejected" });
  fireEvent.click(
    within(screen.getByRole("dialog", { name: "Reject proposal?" })).getByRole("button", {
      name: "Reject",
    }),
  );
  await act(flush);
  expect(settled).toHaveBeenCalledWith("rejected");
  expect(close).toHaveBeenCalledOnce();
  expect(control.env.request.mock.lastCall![0].json).toBeUndefined();
});
test("busy close remains open and a malformed write shows deliberate acceptance recovery", async () => {
  const { close } = await mount();
  const wait = deferred<unknown>();
  control.env.request.mockImplementationOnce(() => wait.promise);
  fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
  await act(flush);
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(close).not.toHaveBeenCalled();
  expect(screen.getByText("Please wait for the proposal action to finish.")).toBeTruthy();
  await act(async () => {
    wait.reject(new ApiFailure("contract"));
    await flush();
  });
  expect(screen.getByRole("button", { name: "Check acceptance" })).toBeTruthy();
  expect((screen.getByLabelText("Amount") as HTMLInputElement).disabled).toBe(true);
});
test("reference failure offers retry without fabricating a draft; accepted read offers history", async () => {
  control.categories = { tag: "failed" };
  const root = await mount();
  expect(screen.queryByRole("form", { name: "Proposal review" })).toBeNull();
  expect(screen.getByRole("button", { name: "Retry categories" })).toBeTruthy();
  root.unmount();
  control.categories = { tag: "ready", data: [fallback] };
  control.env.request.mockResolvedValue({ ...proposalFixture(), status: "accepted" });
  await mount();
  expect(screen.getByRole("link", { name: "View history" })).toBeTruthy();
  expect((screen.getByRole("button", { name: "Accept" }) as HTMLButtonElement).disabled).toBe(true);
});
test("neutral 404 clears private review and viewer cannot submit", async () => {
  control.env.request.mockRejectedValue(new ApiFailure("http", 404));
  const root = await mount();
  expect(screen.getByText("This proposal is unavailable.")).toBeTruthy();
  expect(screen.queryByText("Synthetic grocer")).toBeNull();
  expect(control.loadImage).not.toHaveBeenCalled();
  root.unmount();
  control.env = evidenceEnvironment("viewer");
  control.env.request.mockResolvedValue(proposalFixture());
  await mount();
  expect((screen.getByRole("button", { name: "Accept" }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole("button", { name: "Reject" }) as HTMLButtonElement).disabled).toBe(true);
});

test("Escape cancels nested draft discard without closing or reopening it through the review sheet", async () => {
  const { close } = await mount();
  fireEvent.change(screen.getByLabelText("Merchant"), { target: { value: "Keep correction" } });
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  await act(flush);
  const confirm = screen.getByRole("dialog", { name: "Discard this draft?" });
  fireEvent(confirm, new Event("cancel", { cancelable: true, bubbles: false }));
  await act(flush);
  expect(screen.queryByRole("dialog", { name: "Discard this draft?" })).toBeNull();
  expect(close).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Review receipt" })).toBeTruthy();
});

test("scope loss closes review and purges fields even after a pending proposal GET resolves", async () => {
  const wait = deferred<unknown>();
  control.env.request.mockImplementationOnce(() => wait.promise);
  const { close } = await mount();
  await act(async () => {
    control.env.change({ tag: "closed" });
    await flush();
  });
  await act(async () => {
    wait.resolve(proposalFixture());
    await flush();
  });
  expect(close).toHaveBeenCalledOnce();
  expect(screen.queryByRole("form", { name: "Proposal review" })).toBeNull();
  expect(control.loadImage).not.toHaveBeenCalled();
});

test("item review sits after allocations; a changed row and mark-all confirm only explicit choices", async () => {
  const proposal = proposalFixture();
  proposal.candidate.items = [0, 1].map((index) => ({
    description: `Synthetic item ${index + 1}`,
    category_id: fallback.id,
    total_amount: "1.2500",
    confidence: "0.5",
    sources: [],
  }));
  control.env.request.mockResolvedValue(proposal);
  await mount();
  const disclosure = screen.getByText("Items (2)").closest("details")!;
  expect(disclosure.open).toBe(false);
  expect(disclosure.previousElementSibling?.querySelector("select")).toBeTruthy();
  fireEvent.click(screen.getByText("Items (2)"));
  fireEvent.change(screen.getByLabelText("Item 1: Synthetic item 1. Category"), {
    target: { value: "" },
  });
  expect(screen.getAllByText("Confirmed")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Mark all as correct" }));
  expect(screen.getAllByText("Confirmed")).toHaveLength(2);
  control.env.request.mockRejectedValueOnce(new ApiFailure("unavailable"));
  fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
  await act(flush);
  expect(control.env.request.mock.lastCall![0].json).toMatchObject({
    items: [
      { item_order: 0, category_id: null },
      { item_order: 1, category_id: fallback.id },
    ],
  });
});

test("an item-only confirmation prompts before discarding", async () => {
  const proposal = proposalFixture();
  proposal.candidate.items = [
    { description: "Synthetic item", category_id: fallback.id, confidence: "0.5", sources: [] },
  ];
  control.env.request.mockResolvedValue(proposal);
  const { close } = await mount();
  fireEvent.click(screen.getByText("Items (1)"));
  fireEvent.click(screen.getByRole("button", { name: "Mark all as correct" }));
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(screen.getByRole("dialog", { name: "Discard this draft?" })).toBeTruthy();
  expect(close).not.toHaveBeenCalled();
});
