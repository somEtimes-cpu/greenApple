import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { useRef, useState } from "react";
import { TransactionDraftForm } from "../../features/transactions/transaction-draft-form";
import { proposalDraft, proposalHints } from "../../features/proposals/draft";
import { ProposalViewSchema } from "../../features/proposals/contracts";
import { fallback, proposalFixture } from "../e2e/proposal-support";
import {
  serializeCreate,
  type Draft,
  type ReferenceState,
} from "../../features/transactions/draft";
const refs: ReferenceState = {
  categories: { tag: "ready", data: [fallback] },
  methods: { tag: "failed" },
};
afterEach(cleanup);
function mount(unknown = false) {
  const p = ProposalViewSchema.parse(proposalFixture());
  if (unknown) {
    p.candidate.transaction.direction = null;
    p.candidate.transaction.transaction_kind = null;
  }
  const submit = vi.fn();
  function Harness() {
    const [draft, setDraft] = useState(() => proposalDraft(p, [fallback]));
    const current = useRef(draft);
    const change = (next: Draft) => {
      current.current = next;
      setDraft(next);
    };
    return (
      <TransactionDraftForm
        draft={draft}
        refs={refs}
        errors={{}}
        disabled={false}
        busy={false}
        label="Proposal review"
        hints={proposalHints(p)}
        getDraft={() => current.current}
        onChange={change}
        onSubmit={(d) => submit(serializeCreate(d, refs))}
        onRetryCategories={() => {}}
        onRetryMethods={() => {}}
      >
        <button type="submit">Accept</button>
      </TransactionDraftForm>
    );
  }
  render(<Harness />);
  return submit;
}
test("controlled proposal prefill uses AllocationEditor and associated hints including selector recovery", () => {
  mount();
  expect((screen.getByLabelText("Amount") as HTMLInputElement).value).toBe("54.7525");
  const method = screen.getByLabelText("Payment method");
  const help = document.getElementById(method.getAttribute("aria-describedby")!.split(" ")[0])!;
  expect(help.textContent).toContain("Synthetic card");
  expect(help.textContent).toContain("Payment methods could not be loaded");
  expect((screen.getByText("More").closest("details") as HTMLDetailsElement).open).toBe(true);
  const allocations = screen.getByRole("group", { name: "Allocations" });
  expect(
    document.getElementById(allocations.getAttribute("aria-describedby")!.split(" ").at(-1)!)
      ?.textContent,
  ).toContain("Unclassified is allowed");
  expect((screen.getByLabelText("Category") as HTMLSelectElement).value).toBe(fallback.id);
});
test("unknown direction and kind have no invented selection and invalid submit focuses summary", async () => {
  const submit = mount(true);
  expect((screen.getByRole("radio", { name: "Out" }) as HTMLInputElement).checked).toBe(false);
  expect((screen.getByRole("radio", { name: "In" }) as HTMLInputElement).checked).toBe(false);
  expect((screen.getByLabelText("Kind") as HTMLSelectElement).value).toBe("");
  await act(async () => {
    fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
  });
  expect(submit).not.toHaveBeenCalled();
  expect(document.activeElement).toBe(screen.getByRole("alert", { name: "Review transaction" }));
});
test("amount blur and immediate submit use the current controlled allocation snapshot", async () => {
  const submit = mount();
  const input = screen.getByLabelText("Amount");
  fireEvent.change(input, { target: { value: "12.34" } });
  fireEvent.blur(input);
  await act(async () => {
    fireEvent.submit(screen.getByRole("form", { name: "Proposal review" }));
  });
  expect(screen.queryByRole("alert")?.textContent).toBeUndefined();
  await waitFor(() =>
    expect(submit).toHaveBeenCalledWith(
      expect.objectContaining({
        tag: "valid",
        json: expect.objectContaining({
          amount: "12.3400",
          allocations: [{ category_id: fallback.id, amount: "12.3400" }],
        }),
      }),
    ),
  );
});
