import { act, cleanup, render } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { DotField } from "../../components/ui/dot-field";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test("dot field is decorative and pauses while the tab is hidden", () => {
  const { container } = render(<DotField />);
  const root = container.firstElementChild as HTMLElement;
  expect(root.getAttribute("aria-hidden")).toBe("true");
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  expect(root.hasAttribute("data-paused")).toBe(true);
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  expect(root.hasAttribute("data-paused")).toBe(false);
});

test("an initially hidden tab pauses immediately and removes its listener on unmount", () => {
  vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  const added = vi.spyOn(document, "addEventListener");
  const removed = vi.spyOn(document, "removeEventListener");
  const { container, unmount } = render(<DotField />);
  expect(container.firstElementChild?.hasAttribute("data-paused")).toBe(true);
  const listener = added.mock.calls.find(([event]) => event === "visibilitychange")?.[1];
  expect(listener).toBeDefined();
  unmount();
  expect(removed).toHaveBeenCalledWith("visibilitychange", listener);
});
