import { act, cleanup, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { evidenceEnvironment, deferred, ledger, user } from "./evidence-support";
import { reportGold } from "../e2e/report-support";
import { useMonthSummary } from "../../features/reports/use-month-summary";
import { InstrumentPanel } from "../../components/ui/instrument-panel";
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
  control.env.request.mockImplementation(async (options) =>
    reportGold(new URL(options.path, "https://test.invalid").searchParams.get("month")!),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("chooses the ledger currency and counts other currencies using a scoped no-store read", async () => {
  const { result } = renderHook(useMonthSummary);
  await act(async () => {});
  expect(result.current).toMatchObject({
    tag: "ready",
    currency: { currency: "USD", net: "0.8001" },
    otherCurrencies: 1,
  });
  expect(control.env.request.mock.calls[0][0]).toMatchObject({ method: "GET", cache: "no-store" });
  expect(control.env.request.mock.calls[0][0].path).toContain(
    `/ledgers/${ledger.id}/reports/monthly?month=`,
  );
});

test.each(["switch", "sign-out"])("aborts and ignores a late response after %s", async (change) => {
  const pending = deferred<unknown>();
  control.env.request.mockReturnValueOnce(pending.promise);
  const { result } = renderHook(useMonthSummary);
  const first = control.env.request.mock.calls[0][0];
  const month = new URL(first.path, "https://test.invalid").searchParams.get("month")!;
  control.env.request.mockReturnValue(new Promise(() => {}));
  act(() =>
    control.env.change(
      change === "sign-out"
        ? { tag: "closed" }
        : {
            tag: "ready",
            epoch: 2,
            userId: user.id,
            ledgerId: user.id,
            ledger: { ...ledger, id: user.id },
          },
    ),
  );
  expect(first.signal?.aborted).toBe(true);
  await act(async () => pending.resolve(reportGold(month)));
  expect(result.current.tag).not.toBe("ready");
});

test("checks ownership after await even before a scope notification", async () => {
  const pending = deferred<unknown>();
  control.env.request.mockReturnValueOnce(pending.promise);
  const { result } = renderHook(useMonthSummary);
  const month = new URL(
    control.env.request.mock.calls[0][0].path,
    "https://test.invalid",
  ).searchParams.get("month")!;
  control.env.scope.getSnapshot = () => ({ tag: "closed" });
  await act(async () => pending.resolve(reportGold(month)));
  expect(result.current.tag).not.toBe("ready");
});

test("request failure leaves a quiet unavailable state", async () => {
  control.env.request.mockRejectedValue(new Error("private failure"));
  const { result } = renderHook(useMonthSummary);
  await act(async () => {});
  expect(result.current).toEqual({ tag: "unavailable" });
});

test("authorization loss rejects only the current scope", async () => {
  control.env.request.mockRejectedValue(new ApiFailure("http", 403));
  renderHook(useMonthSummary);
  await act(async () => {});
  expect(control.env.scope.reject).toHaveBeenCalledWith(
    expect.objectContaining({ ledgerId: ledger.id }),
    "permission",
  );
});

test("unmount aborts the summary read", () => {
  control.env.request.mockReturnValue(new Promise(() => {}));
  const { unmount } = renderHook(useMonthSummary);
  const signal = control.env.request.mock.calls[0][0].signal;
  unmount();
  expect(signal?.aborted).toBe(true);
});

test("instrument renders exact signed readouts synchronously under reduced motion", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  render(
    <InstrumentPanel
      label="October summary"
      readouts={[
        { label: "Money out", amount: "2184.20", currency: "USD" },
        { label: "Money in", amount: "4539.90", currency: "USD", signed: true },
        { label: "Net", amount: "2355.70", currency: "USD", signed: true, tone: "glow" },
      ]}
    />,
  );
  expect(screen.getByRole("region", { name: "October summary" })).toBeTruthy();
  for (const text of ["$2,184.20", "+$4,539.90", "+$2,355.70"])
    expect(screen.getByText(text)).toBeTruthy();
});
