import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Dialog, Sheet } from "../../components/ui/dialog";

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = false;
    },
  });
});
afterEach(cleanup);
test("Escape cancel in a nested picker/viewer closes only the inner modal", () => {
  const outer = vi.fn();
  const inner = vi.fn();
  render(
    <Sheet open title="Transaction detail" onClose={outer}>
      <Dialog open title="Evidence image" onClose={inner}>
        Synthetic image
      </Dialog>
    </Sheet>,
  );
  fireEvent(
    screen.getByRole("dialog", { name: "Evidence image" }),
    new Event("cancel", { cancelable: true, bubbles: false }),
  );
  expect(inner).toHaveBeenCalledOnce();
  expect(outer).not.toHaveBeenCalled();
});
