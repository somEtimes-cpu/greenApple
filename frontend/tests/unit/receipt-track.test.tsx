import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  purgeReceiptTracks,
  ReceiptTrack,
  ReceiptTrackScope,
} from "../../features/evidence/receipt-track";
import { springLinear, springSettle, springs } from "../../lib/motion";
import { evidenceEnvironment } from "./evidence-support";

const control = vi.hoisted(() => ({
  env: null as unknown as ReturnType<typeof evidenceEnvironment>,
}));
vi.mock("../../features/transactions/workspace", () => ({
  useWorkspaceScope: () => control.env.scope,
}));
let reduced = false;
let change: (() => void) | undefined;
const cancel = vi.fn();
const animate = vi.fn(() => ({ cancel }));
beforeEach(() => {
  control.env = evidenceEnvironment();
  reduced = false;
  change = undefined;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return reduced;
    },
    addEventListener: (_: string, handler: () => void) => {
      change = handler;
    },
    removeEventListener: vi.fn(),
  }));
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
  purgeReceiptTracks();
});
afterEach(() => {
  cleanup();
  purgeReceiptTracks();
  vi.unstubAllGlobals();
  Reflect.deleteProperty(Element.prototype, "animate");
});

test("first encounter is immediate; returning card scales from its last stage on gentle", () => {
  render(<ReceiptTrack bundleId="a" stage={1} />).unmount();
  expect(animate).not.toHaveBeenCalled();
  const root = render(<ReceiptTrack bundleId="a" stage={2} />);
  expect(animate).toHaveBeenCalledWith(
    [{ transform: `scaleX(${1 / 3})` }, { transform: `scaleX(${2 / 3})` }],
    { duration: springSettle(springs.gentle) * 1000, easing: springLinear(springs.gentle) },
  );
  root.rerender(<ReceiptTrack bundleId="a" stage={3} />);
  expect(animate).toHaveBeenLastCalledWith(
    [{ transform: `scaleX(${2 / 3})` }, { transform: "scaleX(1)" }],
    expect.anything(),
  );
  root.unmount();
  expect(cancel).toHaveBeenCalledTimes(2);
});

test("scope closure purges remembered stages and cancels active fills synchronously", () => {
  render(<ReceiptTrackScope />);
  render(<ReceiptTrack bundleId="a" stage={1} />).unmount();
  render(<ReceiptTrack bundleId="a" stage={2} />);
  act(() => control.env.change({ tag: "closed" }));
  expect(cancel).toHaveBeenCalledTimes(1);
  render(<ReceiptTrack bundleId="a" stage={3} />);
  expect(animate).toHaveBeenCalledTimes(1);
});

test("reduced motion skips rolls and enabling it cancels an active roll", () => {
  render(<ReceiptTrack bundleId="a" stage={1} />).unmount();
  reduced = true;
  render(<ReceiptTrack bundleId="a" stage={2} />).unmount();
  expect(animate).not.toHaveBeenCalled();
  reduced = false;
  render(<ReceiptTrack bundleId="a" stage={3} />);
  expect(animate).toHaveBeenCalledTimes(1);
  reduced = true;
  act(() => change?.());
  expect(cancel).toHaveBeenCalledTimes(1);
});
