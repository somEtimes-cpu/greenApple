import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { HistoryGroups } from "../../features/transactions/history-groups";
import {
  cancelHistoryMotion,
  focusHistoryRow,
  historyCapture,
} from "../../features/transactions/history-motion";
import { withViewTransition } from "../../lib/navigation-transition";
import {
  markSavedTransaction,
  purgeSavedTransaction,
  washSavedTransaction,
} from "../../features/transactions/saved-wash";
import type { TransactionSummary } from "../../features/transactions/contracts";

const id = "00000000-0000-4000-8000-000000000001";
const second = "00000000-0000-4000-8000-000000000002";
const row: TransactionSummary = {
  id,
  direction: "outflow",
  transaction_kind: "purchase",
  amount: "1.0000",
  currency: "USD",
  occurred_on: "2026-10-08",
  occurred_at: null,
  merchant_display_name: "Market",
  source_name: null,
  payment_method_id: null,
  status: "confirmed",
  created_at: "2026-10-08T00:00:00Z",
  updated_at: "2026-10-08T00:00:00Z",
};
function deferred() {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<void>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
function native() {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const calls: {
    update: () => void | Promise<void>;
    ready: ReturnType<typeof deferred>;
    finished: ReturnType<typeof deferred>;
    skipTransition: ReturnType<typeof vi.fn>;
  }[] = [];
  const start = vi.fn((update: () => void | Promise<void>) => {
    const ready = deferred(),
      finished = deferred();
    const skipTransition = vi.fn();
    calls.push({ update, ready, finished, skipTransition });
    return {
      types: new Set<string>(),
      ready: ready.promise,
      finished: finished.promise,
      updateCallbackDone: Promise.resolve(),
      skipTransition,
    } as ViewTransition;
  });
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  return { start, calls };
}
function surfaces() {
  document.body.innerHTML = `<h1 id="history-heading" tabindex="-1">History</h1><a href="#" class="history-row" data-transaction-id="${id}">Market</a><div class="transaction-sheet"><section data-transaction-surface="${id}"></section></div>`;
  return {
    row: document.querySelector<HTMLElement>("a")!,
    panel: document.querySelector<HTMLElement>(".transaction-sheet")!,
  };
}
afterEach(() => {
  cleanup();
  cancelHistoryMotion();
  purgeSavedTransaction();
  document.body.replaceChildren();
  Reflect.deleteProperty(document, "startViewTransition");
  delete document.documentElement.dataset.navigationTransition;
  vi.unstubAllGlobals();
});

test("opening and closing transfer one name, never name the row and panel together", () => {
  const { row, panel } = surfaces();
  // Opening captures the row before the panel exists.
  panel.remove();
  const open = historyCapture({ id, destination: "surface" });
  open.before();
  expect(row.style.viewTransitionName).toBe(`transaction-${id}`);
  document.body.append(panel);
  expect(open.after()).toBe(true);
  expect(row.style.viewTransitionName).toBe("");
  expect(panel.style.viewTransitionName).toBe(`transaction-${id}`);
  open.cleanup();
  const close = historyCapture({ id, destination: "row", returnFocus: true });
  close.before();
  expect(panel.style.viewTransitionName).toBe(`transaction-${id}`);
  panel.remove();
  close.after();
  expect(panel.style.viewTransitionName).toBe("");
  expect(row.style.viewTransitionName).toBe(`transaction-${id}`);
  expect(document.activeElement).toBe(row);
  close.cleanup();
  expect(row.style.viewTransitionName).toBe("");
});

test("list names are stable per id and duplicate DOM copies do not duplicate names", () => {
  const { row, panel } = surfaces();
  panel.remove();
  document.body.append(row.cloneNode(true));
  const another = row.cloneNode(true) as HTMLElement;
  another.dataset.transactionId = second;
  document.body.append(another);
  const capture = historyCapture({ list: document.body });
  capture.before();
  expect(
    Array.from(document.querySelectorAll<HTMLElement>("a"), (el) => el.style.viewTransitionName),
  ).toEqual([`transaction-${id}`, "", `transaction-${second}`]);
  row.remove();
  capture.after();
  expect(row.style.viewTransitionName).toBe("");
  expect(another.style.viewTransitionName).toBe(`transaction-${second}`);
  capture.cleanup();
  expect(another.hasAttribute("style") && another.getAttribute("style") !== "").toBe(false);
});

test.each(["finished", "aborted", "start failure"])("names clean up after %s", async (mode) => {
  const { start, calls } = native();
  const { row, panel } = surfaces();
  panel.remove();
  const update = vi.fn(() => document.body.append(panel));
  if (mode === "start failure")
    start.mockImplementationOnce(() => {
      throw new Error("unavailable");
    });
  withViewTransition(update, historyCapture({ id, destination: "surface" }));
  if (mode !== "start failure") {
    calls[0].update();
    if (mode === "aborted") {
      calls[0].ready.reject(new Error("aborted"));
      calls[0].finished.reject(new Error("aborted"));
    } else calls[0].finished.resolve();
    await act(async () => {});
  }
  expect(update).toHaveBeenCalledOnce();
  expect(row.style.viewTransitionName).toBe("");
  expect(panel.style.viewTransitionName).toBe("");
});

test("replacement and scope purge cancel the prior snapshot and cannot resurrect names", () => {
  const { calls } = native();
  const { panel } = surfaces();
  const first = historyCapture({ id, destination: "surface" });
  withViewTransition(() => {}, first);
  const next = historyCapture({ id, destination: "surface" });
  withViewTransition(() => {}, next);
  expect(calls[0].skipTransition).toHaveBeenCalled();
  first.after();
  cancelHistoryMotion();
  calls[1].update();
  expect(panel.style.viewTransitionName).toBe("");
});

test("missing originating row returns focus to History", () => {
  const { row } = surfaces();
  row.remove();
  focusHistoryRow(id);
  expect(document.activeElement).toBe(document.getElementById("history-heading"));
});

test("an aborted close restores the destination row before its update can run", async () => {
  const { calls } = native();
  const { row, panel } = surfaces();
  const history = document.createElement("section");
  history.className = "transaction-history";
  history.append(row, panel);
  document.body.append(history);
  withViewTransition(
    () => panel.remove(),
    historyCapture({ id, destination: "row", returnFocus: true }),
  );
  expect(history.classList.contains("history-morph-return")).toBe(true);
  calls[0].ready.reject(new Error("aborted"));
  await act(async () => {});
  expect(history.classList.contains("history-morph-return")).toBe(false);
  expect(row.style.viewTransitionName).toBe("");
  await calls[0].update();
  expect(history.classList.contains("history-morph-return")).toBe(false);
});

test("native list reflow captures append, filter removal and clear; first load is instant", async () => {
  const { start, calls } = native();
  const view = render(<HistoryGroups rows={[]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[row]} timezone="UTC" />);
  expect(start).not.toHaveBeenCalled();
  view.rerender(
    <HistoryGroups
      rows={[row, { ...row, id: second, merchant_display_name: "Second" }]}
      timezone="UTC"
    />,
  );
  expect(start).toHaveBeenCalledOnce();
  expect(screen.queryByRole("link", { name: "Second" })).toBeNull();
  act(() => {
    calls[0].update();
  });
  expect(screen.getByRole("link", { name: "Second" }).style.viewTransitionName).toBe(
    `transaction-${second}`,
  );
  calls[0].finished.resolve();
  await act(async () => {});
  view.rerender(<HistoryGroups rows={[]} timezone="UTC" />);
  act(() => {
    calls[1].update();
  });
  expect(screen.queryByRole("link")).toBeNull();
  calls[1].finished.resolve();
  await act(async () => {});
  view.rerender(<HistoryGroups rows={[row]} timezone="UTC" />);
  act(() => {
    calls[2].update();
  });
  expect(start).toHaveBeenCalledTimes(3);
  view.unmount();
  expect(calls[2].skipTransition).toHaveBeenCalled();
});

test.each(["before update", "before ready"])(
  "fast filter results arriving %s preserve the removal snapshot",
  async (arrival) => {
    const { calls } = native();
    const kept = { ...row, id: second, merchant_display_name: "Kept" };
    const view = render(<HistoryGroups rows={[row, kept]} timezone="UTC" />);
    view.rerender(<HistoryGroups rows={[]} timezone="UTC" />);
    expect(screen.getByRole("link", { name: "Market" }).style.viewTransitionName).toBe(
      `transaction-${id}`,
    );
    if (arrival === "before ready") {
      await act(async () => {
        await calls[0].update();
      });
    }
    view.rerender(<HistoryGroups rows={[kept]} timezone="UTC" />);
    expect(calls[0].skipTransition).not.toHaveBeenCalled();
    expect(calls).toHaveLength(1);
    if (arrival === "before update") {
      await act(async () => {
        await calls[0].update();
      });
      expect(screen.getByRole("link", { name: "Kept" }).style.viewTransitionName).toBe(
        `transaction-${second}`,
      );
    }
    expect(screen.queryByRole("link", { name: "Market" })).toBeNull();
    calls[0].ready.resolve();
    calls[0].finished.resolve();
    await act(async () => {});
    if (arrival === "before ready") {
      expect(calls).toHaveLength(2);
      await act(async () => {
        await calls[1].update();
      });
      calls[1].finished.resolve();
      await act(async () => {});
    }
    expect(screen.getAllByRole("link")).toHaveLength(1);
    expect(screen.getByRole("link", { name: "Kept" }).style.viewTransitionName).toBe("");
  },
);

test("filter loading and a fast result commit immediately with reduced motion", () => {
  const { start } = native();
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const kept = { ...row, id: second, merchant_display_name: "Kept" };
  const view = render(<HistoryGroups rows={[row, kept]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[]} timezone="UTC" />);
  expect(screen.queryByRole("link")).toBeNull();
  view.rerender(<HistoryGroups rows={[kept]} timezone="UTC" />);
  expect(screen.getAllByRole("link")).toHaveLength(1);
  expect(start).not.toHaveBeenCalled();
});

test("reduced motion skips native transitions and settles saved colour instantly", () => {
  const { start } = native();
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const { row, panel } = surfaces();
  panel.remove();
  withViewTransition(
    () => document.body.append(panel),
    historyCapture({ id, destination: "surface" }),
  );
  expect(start).not.toHaveBeenCalled();
  markSavedTransaction("ledger", id);
  washSavedTransaction("ledger", id, row);
  expect(row.classList.contains("transaction-saved-wash")).toBe(false);
  expect(panel.style.viewTransitionName).toBe("");
});

test("saved wash uses the returned id once, clears on colour completion and purges with scope", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const { row, panel } = surfaces();
  markSavedTransaction("ledger", id);
  washSavedTransaction("other ledger", id, row);
  washSavedTransaction("ledger", second, row);
  expect(row.classList.contains("transaction-saved-wash")).toBe(false);
  washSavedTransaction("ledger", id, row);
  expect(row.classList.contains("transaction-saved-wash")).toBe(true);
  washSavedTransaction("ledger", id, panel);
  expect(panel.classList.contains("transaction-saved-wash")).toBe(false);
  fireEvent(
    row,
    Object.assign(new Event("transitionend", { bubbles: true }), {
      propertyName: "background-color",
    }),
  );
  expect(row.classList.contains("transaction-saved-wash")).toBe(false);
  markSavedTransaction("ledger", id);
  washSavedTransaction("ledger", id, row);
  purgeSavedTransaction();
  expect(row.classList.contains("transaction-saved-wash")).toBe(false);
});

test("save/reset does not consume the wash on an outgoing row", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false }));
  const view = render(<HistoryGroups rows={[row]} ledgerId="ledger" timezone="UTC" />);
  markSavedTransaction("ledger", id);
  view.rerender(<HistoryGroups rows={[]} ledgerId="ledger" timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[row]} ledgerId="ledger" timezone="UTC" />);
  expect(
    screen.getByRole("link", { name: "Market" }).classList.contains("transaction-saved-wash"),
  ).toBe(true);
});

test("confirmed void removes only its row before a fast audit refresh restores Voided", async () => {
  const { calls } = native();
  const other = { ...row, id: second, merchant_display_name: "Other" };
  const view = render(<HistoryGroups rows={[row, other]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[]} voidedId={id} timezone="UTC" />);
  view.rerender(
    <HistoryGroups rows={[{ ...row, status: "voided" }, other]} voidedId={id} timezone="UTC" />,
  );
  expect(calls).toHaveLength(1);
  act(() => {
    calls[0].update();
  });
  expect(screen.queryByRole("link", { name: "Market" })).toBeNull();
  expect(screen.getByRole("link", { name: "Other" })).toBeTruthy();
  calls[0].finished.resolve();
  await act(async () => {});
  expect(calls).toHaveLength(2);
  act(() => {
    calls[1].update();
  });
  expect(screen.getByRole("link", { name: "Market" }).textContent).toContain("Voided");
  calls[1].finished.resolve();
  await act(async () => {});
});

test("a confirmed void supersedes an unfinished ordinary reflow", async () => {
  const { calls } = native();
  const other = { ...row, id: second, merchant_display_name: "Other" };
  const view = render(<HistoryGroups rows={[row]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[row, other]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[]} voidedId={id} timezone="UTC" />);
  view.rerender(
    <HistoryGroups rows={[{ ...row, status: "voided" }, other]} voidedId={id} timezone="UTC" />,
  );
  expect(calls).toHaveLength(2);
  expect(calls[0].skipTransition).toHaveBeenCalled();
  await calls[0].update();
  calls[0].finished.resolve();
  await act(async () => {
    await calls[1].update();
  });
  expect(screen.queryByRole("link", { name: "Market" })).toBeNull();
  calls[1].finished.resolve();
  await act(async () => {});
  expect(calls).toHaveLength(3);
  await act(async () => {
    await calls[2].update();
  });
  expect(screen.getAllByText("Voided")).toHaveLength(1);
});

test("void refresh stays immediate when reduced motion interrupts an ordinary reflow", async () => {
  const { start, calls } = native();
  const other = { ...row, id: second, merchant_display_name: "Other" };
  const view = render(<HistoryGroups rows={[row]} timezone="UTC" />);
  view.rerender(<HistoryGroups rows={[row, other]} timezone="UTC" />);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  view.rerender(<HistoryGroups rows={[]} voidedId={id} timezone="UTC" />);
  await calls[0].update();
  calls[0].finished.resolve();
  await act(async () => {});
  view.rerender(
    <HistoryGroups rows={[{ ...row, status: "voided" }, other]} voidedId={id} timezone="UTC" />,
  );
  expect(screen.getAllByText("Voided")).toHaveLength(1);
  expect(screen.getAllByRole("link")).toHaveLength(2);
  expect(start).toHaveBeenCalledOnce();
});

test.each(["reduced", "unsupported"])(
  "void refresh failure hides stale rows with %s motion",
  (mode) => {
    native();
    if (mode === "unsupported") Reflect.deleteProperty(document, "startViewTransition");
    else vi.stubGlobal("matchMedia", () => ({ matches: true }));
    const view = render(<HistoryGroups rows={[row, { ...row, id: second }]} timezone="UTC" />);
    const empty: TransactionSummary[] = [];
    view.rerender(<HistoryGroups rows={empty} voidedId={id} timezone="UTC" />);
    // Loading and failed resources both pass the same empty array.
    view.rerender(<HistoryGroups rows={empty} voidedId={id} timezone="UTC" />);
    expect(screen.queryByRole("link")).toBeNull();
  },
);
