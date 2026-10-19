import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ConfirmDialog } from "../../features/transactions/confirm-dialog";
let show: ReturnType<typeof vi.fn>;
let close: ReturnType<typeof vi.fn>;
beforeEach(() => {
  show = vi.fn(function (this: HTMLDialogElement) {
    this.open = true;
  });
  close = vi.fn(function (this: HTMLDialogElement) {
    this.open = false;
  });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: show,
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: close });
});
afterEach(cleanup);
test("named native modal starts on Cancel, Escape/backdrop never confirm and closing restores trigger", () => {
  const trigger = document.createElement("button");
  document.body.append(trigger);
  trigger.focus();
  const cancel = vi.fn();
  const confirm = vi.fn();
  const root = render(
    <ConfirmDialog
      open
      intent="void"
      onCancel={cancel}
      onConfirm={confirm}
      returnFocus={trigger}
    />,
  );
  expect(
    show.mock.calls.length === 1 &&
      document.activeElement === screen.getByRole("button", { name: "Cancel" }),
  ).toBe(true);
  const dialog = screen.getByRole("dialog", { name: "Void this transaction?" });
  expect(
    dialog.getAttribute("aria-describedby") !== null &&
      dialog.textContent?.includes("cannot restore"),
  ).toBe(true);
  fireEvent.click(dialog);
  expect(confirm.mock.calls.length === 0).toBe(true);
  fireEvent(dialog, new Event("cancel", { bubbles: true, cancelable: true }));
  expect(cancel.mock.calls.length === 1 && confirm.mock.calls.length === 0).toBe(true);
  root.rerender(
    <ConfirmDialog
      open={false}
      intent="void"
      onCancel={cancel}
      onConfirm={confirm}
      returnFocus={trigger}
    />,
  );
  expect(document.activeElement === trigger && close.mock.calls.length === 1).toBe(true);
  trigger.remove();
});
test("confirmation latches synchronously, pending cannot cancel, and unmount closes", async () => {
  let resolve!: () => void;
  const confirm = vi.fn(
    () =>
      new Promise<void>((done) => {
        resolve = done;
      }),
  );
  const cancel = vi.fn();
  const root = render(<ConfirmDialog open intent="resend" onCancel={cancel} onConfirm={confirm} />);
  const button = screen.getByRole("button", { name: "Save as another transaction" });
  fireEvent.click(button);
  fireEvent.click(button);
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: true, cancelable: true }));
  expect(
    confirm.mock.calls.length === 1 &&
      cancel.mock.calls.length === 0 &&
      (button as HTMLButtonElement).disabled,
  ).toBe(true);
  root.unmount();
  expect(close.mock.calls.length === 1).toBe(true);
  await act(async () => {
    resolve();
  });
});
test("removed trigger returns focus to safe supplied destination", () => {
  const trigger = document.createElement("button");
  const fallback = document.createElement("h1");
  fallback.tabIndex = -1;
  document.body.append(trigger, fallback);
  const root = render(
    <ConfirmDialog
      open
      intent="discard"
      onCancel={() => {}}
      onConfirm={() => {}}
      returnFocus={trigger}
      fallbackFocus={fallback}
    />,
  );
  trigger.remove();
  root.unmount();
  expect(document.activeElement === fallback).toBe(true);
  fallback.remove();
});
test("removed trigger prefers the page heading over earlier navigation", () => {
  const main = document.createElement("main");
  main.innerHTML =
    '<a href="/transactions">History</a><h1 tabindex="-1">Transaction</h1><button>Void transaction</button>';
  document.body.append(main);
  const trigger = main.querySelector("button")!;
  const root = render(
    <ConfirmDialog
      open
      intent="void"
      onCancel={() => {}}
      onConfirm={() => {}}
      returnFocus={trigger}
    />,
  );
  trigger.remove();
  root.unmount();
  expect(document.activeElement === main.querySelector("h1")).toBe(true);
  main.remove();
});
