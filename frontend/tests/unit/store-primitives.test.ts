import { expect, test, vi } from "vitest";
import { createExternalStore } from "../../lib/external-store";
import { createOperationTracker } from "../../lib/operation-tracker";

test("snapshots stay stable until replaced and subscriptions publish synchronously", () => {
  const initial = { value: 1 };
  const store = createExternalStore(initial);
  const observed: number[] = [];
  const off = store.subscribe(() => observed.push(store.getSnapshot().value));
  expect(store.getSnapshot()).toBe(initial);
  expect(store.getSnapshot()).toBe(store.getSnapshot());
  store.publish({ value: 2 });
  store.publish();
  expect(observed).toEqual([2, 2]);
  off();
  off();
  store.publish({ value: 3 });
  expect(observed).toEqual([2, 2]);
});

test("silent replacement allows scope consumers to purge before workspace notification", () => {
  const workspace = createExternalStore("private");
  const scope = createExternalStore("ready");
  const events: string[] = [];
  scope.subscribe(() => events.push(`purged:${workspace.getSnapshot()}`));
  workspace.subscribe(() => events.push(`notified:${scope.getSnapshot()}`));
  workspace.snapshot = "neutral";
  expect(events).toEqual([]);
  scope.publish("closed");
  workspace.publish();
  expect(events).toEqual(["purged:neutral", "notified:closed"]);
});

test("only the latest attempt on a channel is current, even with identical owner data", () => {
  const tracker = createOperationTracker<string, { epoch: number }>();
  const first = tracker.begin("read", { epoch: 1 });
  const other = tracker.begin("write", { epoch: 1 });
  const second = tracker.begin("read", { epoch: 1 });
  expect(first.controller.signal.aborted).toBe(true);
  expect(tracker.current("read", first)).toBe(false);
  expect(tracker.current("read", second)).toBe(true);
  expect(tracker.current("write", other)).toBe(true);
  tracker.finish("read", first);
  expect(tracker.current("read", second)).toBe(true);
  tracker.finish("read", second);
  expect(tracker.has("read")).toBe(false);
  expect(second.controller.signal.aborted).toBe(false);
});

test("cancellation invalidates pending work across channels and later reuse", () => {
  const tracker = createOperationTracker<string, { ledgerId: string }>();
  const first = tracker.begin("read", { ledgerId: "same-ledger" });
  const other = tracker.begin("write", { ledgerId: "same-ledger" });
  const aborted = vi.fn();
  first.controller.signal.addEventListener("abort", aborted);
  tracker.cancelAll();
  expect(aborted).toHaveBeenCalledOnce();
  expect(other.controller.signal.aborted).toBe(true);
  expect(tracker.has("write")).toBe(false);
  const next = tracker.begin("read", { ledgerId: "same-ledger" });
  expect(tracker.current("read", first)).toBe(false);
  expect(tracker.current("read", next)).toBe(true);
  tracker.cancel("read");
  expect(tracker.current("read", next)).toBe(false);
  expect(tracker.has("read")).toBe(false);
});

test("an externally aborted attempt is never current", () => {
  const tracker = createOperationTracker<string, { epoch: number }>();
  const attempt = tracker.begin("read", { epoch: 1 });
  attempt.controller.abort();
  expect(tracker.current("read", attempt)).toBe(false);
});
