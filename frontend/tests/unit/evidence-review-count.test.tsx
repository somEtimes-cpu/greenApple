import { act, cleanup, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { evidenceEnvironment, deferred, ledger, user } from "./evidence-support";
import {
  useEvidenceReviewCount,
  notifyEvidenceReviewSettled,
} from "../../features/evidence/use-review-count";
import { EvidenceReviewCountSchema } from "../../features/evidence/contracts";
import { AppShell } from "../../components/app-shell";
import { ApiFailure } from "../../lib/api";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
}));
vi.mock("../../app/auth-provider", () => ({ useAuth: () => control.env.auth }));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
beforeEach(() => {
  control.env = evidenceEnvironment();
  control.env.request.mockResolvedValue({ count: 3 });
});
afterEach(cleanup);

test.each([
  { count: -1 },
  { count: 1.5 },
  { count: "3" },
  { count: true },
  { count: 3, extra: 1 },
  {},
  { count: Number.MAX_SAFE_INTEGER + 1 },
])("strict count rejects %j", (body) => {
  expect(EvidenceReviewCountSchema.safeParse(body).success).toBe(false);
});

test("one no-store read feeds both nav links, and zero/failure hides the chip", async () => {
  function Shell() {
    const count = useEvidenceReviewCount("/transactions");
    return (
      <AppShell activePath="/transactions" accountAction={null} reviewCount={count}>
        History
      </AppShell>
    );
  }
  render(<Shell />);
  await act(async () => {});
  // The desktop sidebar says Receipts; the phone tab says Add receipt.
  expect(
    screen.getAllByRole("link", { name: /^(Receipts|Add receipt), 3 to review$/ }),
  ).toHaveLength(2);
  expect(control.env.request).toHaveBeenCalledTimes(1);
  expect(control.env.request.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledger.id}/evidence/review-count`,
    cache: "no-store",
  });
  control.env.request.mockResolvedValue({ count: 0 });
  await act(async () => notifyEvidenceReviewSettled());
  expect(screen.queryByText(/to review/)).toBeNull();
  expect(
    document.querySelectorAll(
      '.desktop-navigation a[href="/evidence"], .tab-bar a[href="/evidence"]',
    ),
  ).toHaveLength(2);
  control.env.request.mockResolvedValue({ count: 2 });
  await act(async () => notifyEvidenceReviewSettled());
  control.env.request.mockRejectedValue(new Error("private failure"));
  await act(async () => notifyEvidenceReviewSettled());
  expect(screen.queryByText(/to review|private failure/)).toBeNull();
});

test("refreshes on receipt boundaries and settled events, not unrelated routes or a timer", async () => {
  const { rerender } = renderHook(({ path }) => useEvidenceReviewCount(path), {
    initialProps: { path: "/transactions" },
  });
  await act(async () => {});
  rerender({ path: "/reports" });
  expect(control.env.request).toHaveBeenCalledTimes(1);
  rerender({ path: "/evidence" });
  await act(async () => {});
  expect(control.env.request).toHaveBeenCalledTimes(2);
  await act(async () => notifyEvidenceReviewSettled());
  expect(control.env.request).toHaveBeenCalledTimes(3);
  rerender({ path: "/transactions" });
  await act(async () => {});
  expect(control.env.request).toHaveBeenCalledTimes(4);
});

test.each(["ledger", "session", "sign-out"])(
  "purges immediately, aborts and ignores late responses after %s change",
  async (change) => {
    const { result } = renderHook(() => useEvidenceReviewCount("/evidence"));
    await act(async () => {});
    expect(result.current).toBe(3);
    const pending = deferred<unknown>();
    control.env.request.mockReturnValueOnce(pending.promise);
    act(notifyEvidenceReviewSettled);
    const signal = control.env.request.mock.calls[1][0].signal;
    control.env.request.mockReturnValue(new Promise(() => {}));
    act(() =>
      control.env.change(
        change === "sign-out"
          ? { tag: "closed" }
          : {
              tag: "ready",
              epoch: 2,
              userId: change === "session" ? ledger.id : user.id,
              ledgerId: change === "ledger" ? user.id : ledger.id,
              ledger: { ...ledger, id: change === "ledger" ? user.id : ledger.id },
            },
      ),
    );
    expect(signal?.aborted).toBe(true);
    expect(result.current).toBeNull();
    await act(async () => pending.resolve({ count: 99 }));
    expect(result.current).toBeNull();
  },
);

test.each([401, 403, 404, 503])(
  "%s hides the chip without touching workspace access",
  async (status) => {
    control.env.request.mockRejectedValue(new ApiFailure("http", status));
    const { result } = renderHook(() => useEvidenceReviewCount("/evidence"));
    await act(async () => {});
    expect(result.current).toBeNull();
    expect(control.env.scope.reject).not.toHaveBeenCalled();
  },
);

test("late authorization failure cannot reject a replacement scope and unmount unsubscribes", async () => {
  const pending = deferred<unknown>();
  control.env.request.mockReturnValueOnce(pending.promise);
  const { result, unmount } = renderHook(() => useEvidenceReviewCount("/evidence"));
  const signal = control.env.request.mock.calls[0][0].signal;
  control.env.scope.getSnapshot = () => ({ tag: "closed" });
  await act(async () => pending.reject(new ApiFailure("http", 403)));
  expect(control.env.scope.reject).not.toHaveBeenCalled();
  expect(result.current).toBeNull();
  unmount();
  expect(signal?.aborted).toBe(true);
  notifyEvidenceReviewSettled();
  expect(control.env.request).toHaveBeenCalledTimes(1);
});

test("does not poll while mounted", async () => {
  vi.useFakeTimers();
  try {
    renderHook(() => useEvidenceReviewCount("/evidence"));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(60_000);
    });
    expect(control.env.request).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
  }
});
