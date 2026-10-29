import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState, type ComponentProps } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { NavigationTransitionProvider, withViewTransition } from "../../lib/navigation-transition";
import { NavigationLink } from "../../components/ui/navigation";

const router = vi.hoisted(() => ({ pathname: "/transactions", push: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => router.pathname,
  useRouter: () => router,
}));
vi.mock("next/link", () => ({
  default: (props: ComponentProps<"a">) => <a {...props} />,
}));

function deferred() {
  let resolve!: () => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<void>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

let reduce = false;
const transitions: {
  update: () => void | Promise<void>;
  finished: ReturnType<typeof deferred>;
  ready: ReturnType<typeof deferred>;
  skipTransition: ReturnType<typeof vi.fn>;
  direction: string | undefined;
}[] = [];
const start = vi.fn((update: () => void | Promise<void>) => {
  const transition = {
    update,
    finished: deferred(),
    ready: deferred(),
    skipTransition: vi.fn(),
    direction: document.documentElement.dataset.nav,
  };
  transitions.push(transition);
  return {
    finished: transition.finished.promise,
    ready: transition.ready.promise,
    skipTransition: transition.skipTransition,
  };
});

beforeEach(() => {
  vi.useFakeTimers();
  reduce = false;
  transitions.length = 0;
  router.pathname = "/transactions";
  router.push.mockReset();
  start.mockClear();
  vi.stubGlobal("matchMedia", () => ({ matches: reduce }));
  Object.defineProperty(document, "startViewTransition", { configurable: true, value: start });
});
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(document, "startViewTransition");
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function Links() {
  return (
    <NavigationTransitionProvider>
      <NavigationLink activePath={router.pathname} href="/reports">
        Reports
      </NavigationLink>
      <NavigationLink activePath={router.pathname} href="/">
        Today
      </NavigationLink>
      <NavigationLink activePath={router.pathname} href="/transactions">
        History
      </NavigationLink>
    </NavigationTransitionProvider>
  );
}

test("navigation snapshots before push and releases on the destination commit without a frame", async () => {
  const view = render(<Links />);
  fireEvent.click(screen.getByText("Reports"));
  expect(start).toHaveBeenCalledOnce();
  expect(transitions[0].direction).toBe("forward");
  expect(router.push).not.toHaveBeenCalled();
  let committed = false;
  const update = transitions[0].update() as Promise<void>;
  void update.then(() => {
    committed = true;
  });
  expect(router.push).toHaveBeenCalledWith("/reports");
  await act(() => vi.advanceTimersByTimeAsync(16));
  expect(committed).toBe(false);
  router.pathname = "/reports";
  // Frames are suspended during a real view-transition capture, so release must not wait for one.
  vi.stubGlobal("requestAnimationFrame", () => {
    throw new Error("release must not wait for an animation frame");
  });
  view.rerender(<Links />);
  await update;
  expect(committed).toBe(true);
  expect(document.documentElement.dataset.nav).toBe("forward");
  transitions[0].finished.resolve();
  await act(async () => {});
  expect(document.documentElement.dataset.nav).toBeUndefined();
  expect(vi.getTimerCount()).toBe(0);
});

test("the watchdog releases a missing pathname commit after 1500 ms", async () => {
  render(<Links />);
  fireEvent.click(screen.getByText("Today"));
  expect(transitions[0].direction).toBe("back");
  let committed = false;
  const update = transitions[0].update() as Promise<void>;
  void update.then(() => {
    committed = true;
  });
  await act(() => vi.advanceTimersByTimeAsync(1499));
  expect(committed).toBe(false);
  await act(() => vi.advanceTimersByTimeAsync(1));
  expect(committed).toBe(true);
  transitions[0].finished.resolve();
  await act(async () => {});
  expect(document.documentElement.dataset.nav).toBeUndefined();
});

test("replacement and unmount release pending snapshots without stale pushes or direction cleanup", async () => {
  const view = render(<Links />);
  fireEvent.click(screen.getByText("Reports"));
  fireEvent.click(screen.getByText("Today"));
  expect(transitions[0].skipTransition).toHaveBeenCalledOnce();
  await transitions[0].update();
  expect(router.push).not.toHaveBeenCalled();
  transitions[0].finished.resolve();
  await act(async () => {});
  expect(document.documentElement.dataset.nav).toBe("back");
  const update = transitions[1].update();
  view.unmount();
  await update;
  expect(transitions[1].skipTransition).toHaveBeenCalledOnce();
  expect(document.documentElement.dataset.nav).toBeUndefined();
  expect(vi.getTimerCount()).toBe(0);
});

test("a rejected transition clears its direction and watchdog", async () => {
  render(<Links />);
  fireEvent.click(screen.getByText("Reports"));
  const update = transitions[0].update();
  transitions[0].ready.reject(new Error("snapshot skipped"));
  transitions[0].finished.reject(new Error("navigation failed"));
  await act(async () => {});
  await update;
  expect(document.documentElement.dataset.nav).toBeUndefined();
  expect(vi.getTimerCount()).toBe(0);
});

test("a native start failure falls back to one push and releases the watchdog", () => {
  start.mockImplementationOnce(() => {
    throw new Error("snapshot unavailable");
  });
  render(<Links />);
  fireEvent.click(screen.getByText("Reports"));
  expect(router.push).toHaveBeenCalledExactlyOnceWith("/reports");
  expect(document.documentElement.dataset.nav).toBeUndefined();
  expect(vi.getTimerCount()).toBe(0);
});

test.each(["unsupported", "reduced", "same path"])("%s navigation bypasses snapshots", (mode) => {
  if (mode === "unsupported") Reflect.deleteProperty(document, "startViewTransition");
  if (mode === "reduced") reduce = true;
  render(<Links />);
  fireEvent.click(screen.getByText(mode === "same path" ? "History" : "Reports"));
  expect(start).not.toHaveBeenCalled();
  expect(router.push).toHaveBeenCalledWith(mode === "same path" ? "/transactions" : "/reports");
  expect(document.documentElement.dataset.nav).toBeUndefined();
});

test.each([
  { metaKey: true },
  { ctrlKey: true },
  { shiftKey: true },
  { altKey: true },
  { button: 1 },
])("modified clicks retain Link behavior: %o", (event) => {
  render(<Links />);
  expect(fireEvent.click(screen.getByText("Reports"), event)).toBe(true);
  expect(start).not.toHaveBeenCalled();
  expect(router.push).not.toHaveBeenCalled();
});

test("keyboard-generated primary clicks use the navigation transition", () => {
  render(<Links />);
  expect(fireEvent.click(screen.getByText("Reports"), { detail: 0, button: 0 })).toBe(false);
  expect(start).toHaveBeenCalledOnce();
});

test.each(["supported", "unsupported", "reduced"])(
  "same-route updates commit synchronously: %s",
  (mode) => {
    if (mode === "unsupported") Reflect.deleteProperty(document, "startViewTransition");
    if (mode === "reduced") reduce = true;
    function StateChange() {
      const [value, setValue] = useState("before");
      return <button onClick={() => withViewTransition(() => setValue("after"))}>{value}</button>;
    }
    render(<StateChange />);
    fireEvent.click(screen.getByText("before"));
    if (mode === "supported") {
      expect(start).toHaveBeenCalledOnce();
      expect(screen.getByText("before")).toBeTruthy();
      act(() => {
        transitions[0].update();
        expect(screen.getByText("after")).toBeTruthy();
      });
    } else {
      expect(start).not.toHaveBeenCalled();
      expect(screen.getByText("after")).toBeTruthy();
    }
    expect(document.documentElement.dataset.nav).toBeUndefined();
  },
);
