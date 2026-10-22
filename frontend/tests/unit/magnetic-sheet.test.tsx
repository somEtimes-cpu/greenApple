import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MagneticSheet, reviewDetents, nearestDetent } from "../../components/ui/magnetic-sheet";
beforeEach(() => {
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
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: false, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
  );
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
test("detents are ordered unique and clamp tiny viewports; velocity changes destination", () => {
  expect(reviewDetents(800)).toEqual([264, 440.00000000000006, 800]);
  expect(reviewDetents(100)).toEqual([100]);
  expect(nearestDetent([192, 440, 800], 460, 0)).toBe(1);
  expect(nearestDetent([192, 440, 800], 460, 1000)).toBe(2);
});
test("native labelled sheet selects sizes, expands for editing, and preserves form identity", () => {
  const close = vi.fn();
  render(
    <MagneticSheet open title="Review receipt" onClose={close}>
      <input aria-label="Correction" defaultValue="keep" />
    </MagneticSheet>,
  );
  const field = screen.getByLabelText("Correction");
  const size = screen.getByLabelText("Review size") as HTMLSelectElement;
  expect(size.value).toBe("1");
  fireEvent.change(size, { target: { value: "0" } });
  expect(size.value).toBe("0");
  fireEvent.focus(field);
  expect(size.value).toBe("2");
  expect(screen.getByLabelText("Correction")).toBe(field);
  fireEvent.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(close).toHaveBeenCalledOnce();
});
test("grip rejects secondary pointers and cancelled drag returns to starting stop", () => {
  vi.stubGlobal(
    "PointerEvent",
    class extends MouseEvent {
      pointerId: number;
      isPrimary: boolean;
      constructor(type: string, init: PointerEventInit) {
        super(type, init);
        this.pointerId = init.pointerId ?? 1;
        this.isPrimary = init.isPrimary ?? true;
      }
    },
  );
  render(
    <MagneticSheet open title="Review receipt" onClose={() => {}}>
      <input aria-label="Correction" />
    </MagneticSheet>,
  );
  const grip = document.querySelector(".review-grip")!;
  const size = screen.getByLabelText("Review size") as HTMLSelectElement;
  Object.assign(grip, { setPointerCapture: vi.fn(), releasePointerCapture: vi.fn() });
  fireEvent.pointerDown(grip, { pointerId: 2, isPrimary: false, clientY: 400 });
  expect(grip.getAttribute("data-dragging")).not.toBe("true");
  fireEvent.pointerDown(grip, { pointerId: 1, isPrimary: true, clientY: 400 });
  fireEvent.pointerMove(grip, { pointerId: 1, clientY: 200 });
  fireEvent.pointerCancel(grip, { pointerId: 1 });
  expect(size.value).toBe("1");
});
test("reduced motion disables grip and size selector still works", () => {
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
  );
  render(
    <MagneticSheet open title="Review receipt" onClose={() => {}}>
      Content
    </MagneticSheet>,
  );
  expect(document.querySelector(".review-grip")?.getAttribute("data-disabled")).toBe("true");
  fireEvent.change(screen.getByLabelText("Review size"), { target: { value: "0" } });
  expect((screen.getByLabelText("Review size") as HTMLSelectElement).value).toBe("0");
});

test("visual viewport resizing clamps an active drag and selector without remounting fields", () => {
  const viewport = Object.assign(new EventTarget(), { height: 800, offsetTop: 0 });
  vi.stubGlobal("visualViewport", viewport);
  vi.stubGlobal(
    "PointerEvent",
    class extends MouseEvent {
      pointerId = 1;
      isPrimary = true;
    },
  );
  render(
    <MagneticSheet open title="Review receipt" onClose={() => {}}>
      <input aria-label="Retained" defaultValue="correction" />
    </MagneticSheet>,
  );
  const field = screen.getByLabelText("Retained");
  const grip = document.querySelector(".review-grip")!;
  Object.assign(grip, { setPointerCapture: vi.fn() });
  fireEvent.pointerDown(grip, { clientY: 400, button: 0 });
  viewport.height = 180;
  act(() => {
    viewport.dispatchEvent(new Event("resize"));
  });
  expect(document.querySelector("dialog")!.style.getPropertyValue("--review-height")).toBe("168px");
  expect(screen.getByLabelText("Retained")).toBe(field);
  expect((screen.getByLabelText("Review size") as HTMLSelectElement).options).toHaveLength(1);
});
