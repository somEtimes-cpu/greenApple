import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import EvidencePage from "../../app/evidence/page";
import { EvidenceView } from "../../features/evidence/evidence-view";
import { EvidenceProvider } from "../../features/evidence/provider";
import { evidenceEnvironment, list, user, flush, ledger } from "./evidence-support";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/evidence" }));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
vi.mock("../../features/proposals/proposal-review", () => ({
  ProposalReview: ({ bundle, onClose }: { bundle: { id: string }; onClose: () => void }) => (
    <div role="dialog" aria-label="Existing review">
      <span>{bundle.id}</span>
      <button onClick={onClose}>Close</button>
    </div>
  ),
}));
beforeEach(() => {
  control.env = evidenceEnvironment();
  control.env.request.mockResolvedValue({
    ...list,
    items: [
      {
        ...list.items[0],
        status: "review_required",
        pending_proposal_id: user.id,
        first_file: null,
      },
    ],
  });
});
afterEach(cleanup);

test("review URL validates UUID and uses only the current ledger's pending list entry", async () => {
  const page = await EvidencePage({ searchParams: Promise.resolve({ review: list.items[0].id }) });
  render(<EvidenceProvider>{page}</EvidenceProvider>);
  await act(flush);
  expect(screen.getByRole("dialog", { name: "Existing review" }).textContent).toContain(
    list.items[0].id,
  );
  expect(
    control.env.request.mock.calls.filter(([options]) => !options.path.endsWith("/counts")),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test.each(["not-an-id", user.id, undefined])(
  "unmatched/invalid review %s never opens or fetches a proposal",
  async (review) => {
    render(
      <EvidenceProvider>
        {await EvidencePage({ searchParams: Promise.resolve({ review }) })}
      </EvidenceProvider>,
    );
    await act(flush);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      control.env.request.mock.calls.filter(([options]) => !options.path.endsWith("/counts")),
    ).toHaveLength(1);
  },
);

test("review selection disappears with ledger scope, including late prior list responses", async () => {
  render(
    <EvidenceProvider>
      <EvidenceView reviewBundleId={list.items[0].id} />
    </EvidenceProvider>,
  );
  await act(flush);
  expect(screen.getByRole("dialog")).toBeTruthy();
  act(() =>
    control.env.change({
      tag: "ready",
      epoch: 2,
      userId: user.id,
      ledgerId: user.id,
      ledger: { ...ledger, id: user.id },
    }),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
});
