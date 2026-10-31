import { afterEach, expect, test, vi } from "vitest";
import { createReportPresentation } from "../../features/reports/motion";
import { createExternalStore } from "../../lib/external-store";
import type { ReportState } from "../../features/reports/controller";
import type { WorkspaceScope } from "../../features/transactions/workspace";
import { reportGold } from "../e2e/report-support";

const disposers: (() => void)[] = [];
afterEach(() => {
  disposers.splice(0).forEach((dispose) => dispose());
  document.body.replaceChildren();
  Reflect.deleteProperty(document, "startViewTransition");
  vi.unstubAllGlobals();
});
function setup(reduced = false) {
  let changed!: () => void;
  const preference = {
    matches: reduced,
    addEventListener: (_: string, fn: () => void) => {
      changed = fn;
    },
    removeEventListener: vi.fn(),
  };
  vi.stubGlobal("matchMedia", () => preference);
  const calls: {
    update: () => unknown;
    ready: Promise<void>;
    skipTransition: ReturnType<typeof vi.fn<() => void>>;
    finish: () => void;
  }[] = [];
  const start = vi.fn((update: () => unknown) => {
    let finish!: () => void;
    const finished = new Promise<void>((resolve) => {
      finish = resolve;
    });
    let captured!: () => void;
    let skipped!: (reason: Error) => void;
    const ready = new Promise<void>((resolve, reject) => {
      captured = resolve;
      skipped = reject;
    });
    const call = {
      update: async () => {
        await update();
        captured();
      },
      ready,
      skipTransition: vi.fn(() => {
        skipped(new Error("capture skipped"));
        finish();
      }),
      finish,
    };
    calls.push(call);
    return { ready, finished, skipTransition: call.skipTransition };
  });
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
  const scope = createExternalStore<WorkspaceScope>({ tag: "closed" });
  const store = createExternalStore<ReportState>({
    tag: "ready",
    draftMonth: "2026-09",
    appliedMonth: "2026-09",
    monthError: null,
    retryAt: 0,
    resource: { tag: "idle" },
  });
  const presentation = createReportPresentation(store, { ...scope, reject: vi.fn() });
  const notify = vi.fn(() => {
    document.body.innerHTML =
      presentation.getSnapshot().resource.tag === "ready"
        ? '<li data-report-row="USD-category">Synthetic row</li>'
        : "";
  });
  const dispose = presentation.subscribe(notify);
  disposers.push(dispose);
  const ready = () =>
    store.publish({ ...store.snapshot, resource: { tag: "ready", data: reportGold("2026-09") } });
  const loading = () => store.publish({ ...store.snapshot, resource: { tag: "loading" } });
  return {
    presentation,
    start,
    calls,
    scope,
    store,
    notify,
    ready,
    loading,
    preference,
    change: () => changed(),
    dispose,
  };
}
test("money-in updates before capture coalesce into one ready transition", async () => {
  const state = setup();
  state.ready();
  const previous = state.presentation.getSnapshot();
  state.loading();
  state.ready();
  state.store.publish({ ...state.store.snapshot, draftMonth: "2026-10" });
  expect(state.calls).toHaveLength(1);
  expect(state.calls[0].skipTransition).not.toHaveBeenCalled();
  expect(state.presentation.getSnapshot()).toBe(previous);
  await state.calls[0].update();
  await expect(state.calls[0].ready).resolves.toBeUndefined();
  expect(state.presentation.getSnapshot()).toBe(state.store.snapshot);
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe(
    "report-usd-category",
  );
  state.store.publish({ ...state.store.snapshot, draftMonth: "2026-11" });
  expect(state.presentation.getSnapshot().draftMonth).toBe("2026-10");
  state.calls[0].finish();
  await Promise.resolve();
  expect(state.calls).toHaveLength(1);
  expect(state.presentation.getSnapshot()).toBe(state.store.snapshot);
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe("");
});
test("money-in updates after capture wait for the current transition to finish", async () => {
  const state = setup();
  state.ready();
  expect(state.start).not.toHaveBeenCalled();
  state.loading();
  expect(state.store.snapshot.resource.tag).toBe("loading");
  expect(state.presentation.getSnapshot().resource.tag).toBe("ready");
  expect(state.notify).toHaveBeenCalledTimes(1);
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe(
    "report-usd-category",
  );
  await state.calls[0].update();
  expect(document.querySelector("li")).toBeNull();
  state.ready();
  expect(state.calls[0].skipTransition).not.toHaveBeenCalled();
  expect(state.calls).toHaveLength(1);
  expect(state.store.snapshot.resource.tag).toBe("ready");
  expect(state.presentation.getSnapshot().resource.tag).toBe("loading");
  state.calls[0].finish();
  await Promise.resolve();
  expect(state.calls).toHaveLength(2);
  expect(document.querySelector("li")).toBeNull();
  await state.calls[1].update();
  await expect(state.calls[1].ready).resolves.toBeUndefined();
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe(
    "report-usd-category",
  );
  state.calls[1].finish();
  await Promise.resolve();
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe("");
});
test("scope revocation cancels snapshots and publishes the closed state synchronously", async () => {
  const state = setup();
  state.ready();
  state.loading();
  state.scope.publish({ tag: "closed" });
  expect(state.calls[0].skipTransition).toHaveBeenCalledOnce();
  state.store.publish({ ...state.store.snapshot, tag: "closed", resource: { tag: "idle" } });
  expect(document.querySelector("li")).toBeNull();
  await state.calls[0].update();
  expect(document.querySelector("li")).toBeNull();
  expect(state.calls).toHaveLength(1);
});
test.each(["reduce", "unsupported"])(
  "%s updates immediately with zero native transitions",
  (mode) => {
    const state = setup(mode === "reduce");
    if (mode === "unsupported") Reflect.deleteProperty(document, "startViewTransition");
    state.ready();
    state.loading();
    expect(document.querySelector("li")).toBeNull();
    state.ready();
    expect(document.querySelector("li")).not.toBeNull();
    expect(state.start).not.toHaveBeenCalled();
  },
);
test("live reduced motion and teardown cancel native motion without stale notifications", async () => {
  const state = setup();
  state.ready();
  state.loading();
  state.preference.matches = true;
  state.change();
  expect(state.calls[0].skipTransition).toHaveBeenCalledOnce();
  state.dispose();
  await state.calls[0].update();
  expect(state.notify).toHaveBeenCalledTimes(2);
  expect(state.presentation.getSnapshot().resource.tag).toBe("loading");
  expect(document.querySelector("li")).toBeNull();
});

test("failed native capture still publishes the latest functional state", () => {
  const state = setup();
  state.ready();
  state.start.mockImplementation(() => {
    throw new Error("snapshot unavailable");
  });
  state.loading();
  expect(state.presentation.getSnapshot().resource.tag).toBe("loading");
  expect(document.querySelector("li")).toBeNull();
});

test("a skipped native snapshot publishes coalesced state without retrying capture", async () => {
  const state = setup();
  state.ready();
  state.loading();
  state.ready();
  state.calls[0].skipTransition();
  await Promise.resolve();
  expect(state.presentation.getSnapshot()).toBe(state.store.snapshot);
  expect(document.querySelector<HTMLElement>("li")?.style.viewTransitionName).toBe("");
  await state.calls[0].update();
  expect(state.calls).toHaveLength(1);
});

test.each(["scope", "reduce", "unmount"])(
  "%s cancels an in-flight snapshot and discards its queued transition",
  async (reason) => {
    const state = setup();
    state.ready();
    state.loading();
    await state.calls[0].update();
    state.ready();
    const notifications = state.notify.mock.calls.length;
    if (reason === "scope") {
      state.scope.publish({ tag: "closed" });
      state.store.publish({ ...state.store.snapshot, tag: "closed", resource: { tag: "idle" } });
      expect(state.presentation.getSnapshot().tag).toBe("closed");
    } else if (reason === "reduce") {
      state.preference.matches = true;
      state.change();
      expect(state.presentation.getSnapshot()).toBe(state.store.snapshot);
    } else state.dispose();
    await Promise.resolve();
    expect(state.calls[0].skipTransition).toHaveBeenCalledOnce();
    expect(state.calls).toHaveLength(1);
    expect(document.querySelector('[style*="view-transition-name"]')).toBeNull();
    if (reason === "unmount") expect(state.notify).toHaveBeenCalledTimes(notifications);
  },
);
