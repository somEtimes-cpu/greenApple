import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { AppShell } from "../../components/app-shell";
import { Button } from "../../components/ui/button";
import { Chip } from "../../components/ui/chip";
import { Field, Input, Select, Textarea } from "../../components/ui/field";
import { MoneyInput } from "../../components/ui/money-input";
import { SegmentedControl } from "../../components/ui/segmented-control";
import { Dialog, Sheet } from "../../components/ui/dialog";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

test("capture button uses the leaf variant and keeps its name", () => {
  render(<Button variant="capture">Capture receipt</Button>);
  expect(screen.getByRole("button", { name: "Capture receipt" }).className).toContain(
    "ui-button-capture",
  );
});

test("icon button is a named flat circle", () => {
  render(<Button size="icon" aria-label="Refresh" />);
  const button = screen.getByRole("button", { name: "Refresh" });
  expect(button.className).toContain("ui-button-icon");
  expect(button.className).not.toContain("glass");
});

test("chip defaults to the leaf tone", () => {
  render(<Chip>Balanced</Chip>);
  expect(screen.getByText("Balanced").className).toContain("ui-chip-leaf");
});

test("desktop sidebar orders destinations and offers Add payment then Add receipt", () => {
  render(
    <AppShell
      ledgerName="Synthetic ledger"
      activePath="/reports"
      accountAction={<Button>Sign out</Button>}
    >
      <h1>R</h1>
    </AppShell>,
  );
  const side = document.querySelector(".top-bar") as HTMLElement;
  expect(within(side).getByRole("navigation", { name: "Transactions" })).toBeTruthy();
  expect(within(side).getByRole("link", { name: "Today" }).getAttribute("href")).toBe("/");
  expect(side.querySelector(".top-bar-ledger")?.getAttribute("title")).toBe("Synthetic ledger");
  expect(within(side).getByRole("link", { name: "Reports" }).getAttribute("aria-current")).toBe(
    "page",
  );
  expect(within(side).getByRole("link", { name: "Receipts" }).getAttribute("href")).toBe(
    "/evidence",
  );
  const links = within(side)
    .getAllByRole("link")
    .map((link) => link.textContent?.trim());
  expect(links.indexOf("Add payment")).toBeLessThan(links.indexOf("Add receipt"));
  expect(screen.getAllByRole("link", { name: "Add receipt" })).toHaveLength(2);
});

test("read-only shell hides capture and creation", () => {
  render(
    <AppShell
      ledgerName="Viewer ledger"
      readOnly
      activePath="/targets"
      accountAction={<Button>Sign out</Button>}
    >
      <h1>T</h1>
    </AppShell>,
  );
  // The phone tab still opens Receipts, where a viewer sees saved receipts only.
  const top = within(document.querySelector(".top-bar") as HTMLElement);
  expect(top.queryByRole("link", { name: "Add receipt" })).toBeNull();
  expect(top.queryByRole("link", { name: "Add payment" })).toBeNull();
});

test("phone tabs start with Add receipt and end with Account; entry focus hides them", () => {
  const { rerender } = render(
    <AppShell ledgerName={"L".repeat(80)} activePath="/reports" accountAction={null}>
      <h1>R</h1>
    </AppShell>,
  );
  const tabs = document.querySelector(".tab-bar") as HTMLElement;
  expect(
    within(tabs)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual(["/evidence", "/transactions", "/reports", "/account"]);
  const top = document.querySelector(".top-bar") as HTMLElement;
  expect(top.querySelector(".top-bar-ledger")?.getAttribute("title")).toBe("L".repeat(80));
  expect(within(top).getByRole("link", { name: "Add payment" }).getAttribute("href")).toBe(
    "/transactions/new",
  );
  for (const activePath of [
    "/transactions/new",
    "/transactions/00000000-0000-4000-8000-000000000001/edit",
  ]) {
    rerender(
      <AppShell activePath={activePath} accountAction={null}>
        <h1>Entry</h1>
      </AppShell>,
    );
    expect(document.querySelector(".tab-bar")).toBeNull();
  }
});

test("fields associate labels, required state, hints and errors without losing native refs", () => {
  const input = createRef<HTMLInputElement>();
  const select = createRef<HTMLSelectElement>();
  const textarea = createRef<HTMLTextAreaElement>();
  render(
    <>
      <Field label="Amount" hint="Exact decimal" error="Review amount" required>
        <MoneyInput ref={input} aria-describedby="existing" defaultValue="54.7525" />
      </Field>
      <Field label="Category">
        <Select ref={select}>
          <option>Unclassified</option>
        </Select>
      </Field>
      <Field label="Notes">
        <Textarea ref={textarea} />
      </Field>
      <Field label="Merchant">
        <Input />
      </Field>
    </>,
  );
  expect(screen.getByRole("textbox", { name: "Amount" })).toBe(input.current);
  expect(input.current?.required).toBe(true);
  expect(input.current?.value).toBe("54.7525");
  expect(input.current?.inputMode).toBe("decimal");
  expect(input.current?.getAttribute("aria-invalid")).toBe("true");
  expect(input.current?.getAttribute("aria-describedby")).toContain("existing");
  const descriptions = input
    .current!.getAttribute("aria-describedby")!
    .split(" ")
    .slice(1)
    .map((id) => document.getElementById(id)?.textContent);
  expect(descriptions).toEqual(["Exact decimal", "Review amount"]);
  expect(screen.getByLabelText("Category")).toBe(select.current);
  expect(screen.getByLabelText("Notes")).toBe(textarea.current);
});

test.each([
  ["54.7500", "USD", "54.75", "$"],
  ["40.0000", "USD", "40.00", "$"],
  ["54.7525", "EUR", "54.7525", "€"],
  ["54.0000", "JPY", "54", "¥"],
  ["1.2000", "KWD", "1.200", "KWD"],
  ["999999999999999.9999", "USD", "999999999999999.9999", "$"],
])(
  "money input displays %s %s without changing the supplied decimal",
  (value, currency, expected, symbol) => {
    const change = vi.fn();
    const blur = vi.fn();
    render(
      <Field label="Amount">
        <MoneyInput
          value={value}
          currency={currency}
          currencyPrefix
          placeholder="0.00"
          onChange={change}
          onBlur={blur}
        />
      </Field>,
    );
    const input = screen.getByLabelText("Amount") as HTMLInputElement;
    expect(input.value).toBe(expected);
    expect(input.placeholder).toBe("0.00");
    expect(document.querySelector(".money-input-prefix")?.textContent).toBe(symbol);
    fireEvent.focus(input);
    fireEvent.blur(input);
    expect(input.value).toBe(expected);
    expect(change).not.toHaveBeenCalled();
    expect(blur).toHaveBeenCalledOnce();
  },
);

test("segmented direction uses a named native radio group and preserves disabled state", () => {
  const change = vi.fn();
  const root = render(
    <SegmentedControl
      id="entry-direction"
      aria-invalid
      aria-describedby="direction-error"
      value="outflow"
      onChange={change}
    />,
  );
  const group = screen.getByRole("group", { name: "Direction" });
  expect(group.id).toBe("entry-direction");
  expect(group.getAttribute("aria-invalid")).toBe("true");
  expect(group.getAttribute("aria-describedby")).toBe("direction-error");
  expect((within(group).getByRole("radio", { name: "Out" }) as HTMLInputElement).checked).toBe(
    true,
  );
  fireEvent.click(within(group).getByRole("radio", { name: "In" }));
  expect(change).toHaveBeenCalledWith("inflow");
  root.rerender(<SegmentedControl value="inflow" disabled onChange={change} />);
  expect((group as HTMLFieldSetElement).disabled).toBe(true);
});

test("shell owns navigation, ledger title, account actions and a single content landmark", () => {
  render(
    <AppShell
      ledgerName="Synthetic ledger"
      activePath="/reports"
      accountAction={<Button>Sign out</Button>}
    >
      <h1>Monthly cash flow</h1>
    </AppShell>,
  );
  expect(screen.getAllByRole("main")).toHaveLength(1);
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Monthly cash flow");
  expect(screen.getByRole("link", { name: "Skip to content" }).getAttribute("href")).toBe(
    "#main-content",
  );
  expect(screen.getAllByRole("link", { name: "History" })).toHaveLength(2);
  expect(screen.getAllByRole("link", { name: "Add payment" })).toHaveLength(1);
  expect(
    screen
      .getAllByRole("link", { name: "Reports" })
      .every((link) => link.getAttribute("aria-current") === "page"),
  ).toBe(true);
  const account = screen.getByRole("button", { name: "Account" });
  const details = account.parentElement as HTMLDetailsElement;
  act(() => {
    details.open = true;
  });
  expect(within(details).getByRole("link", { name: "Choose ledger" }).getAttribute("href")).toBe(
    "/?ledgers",
  );
  expect(within(details).getByRole("button", { name: "Sign out" })).toBeTruthy();
  fireEvent.keyDown(account, { key: "Escape" });
  expect(details.open).toBe(false);
  expect(document.activeElement).toBe(account);
});

test.each(["/transactions/new", "/transactions/00000000-0000-4000-8000-000000000001/edit"])(
  "entry focus mode omits the mobile tab bar on %s",
  (activePath) => {
    render(
      <AppShell
        ledgerName="Synthetic ledger"
        activePath={activePath}
        accountAction={<Button>Sign out</Button>}
      >
        <h1>Transaction</h1>
      </AppShell>,
    );
    expect(document.querySelector(".tab-bar")).toBeNull();
    expect(document.querySelector(".desktop-navigation")).toBeTruthy();
  },
);

test("read-only shell removes both creation entry points", () => {
  render(
    <AppShell
      ledgerName="Viewer ledger"
      readOnly
      activePath="/targets"
      accountAction={<Button>Sign out</Button>}
    >
      <h1>Targets</h1>
    </AppShell>,
  );
  expect(screen.queryByRole("link", { name: "Add payment" })).toBeNull();
  expect(screen.getByText("Read-only")).toBeTruthy();
});

test.each([
  ["/reports", "Reports"],
  ["/targets", "Monthly targets"],
  ["/transactions", "History"],
])(
  "shell supplies an aria-hidden compact title on %s and preserves the sole h1 and ledger link",
  (activePath, title) => {
    render(
      <AppShell
        ledgerName="Synthetic ledger"
        activePath={activePath}
        accountAction={<Button>Sign out</Button>}
      >
        <h1>{title}</h1>
      </AppShell>,
    );
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(title);
    const compact = document.querySelector(".top-bar-compact-title");
    expect(compact?.textContent).toBe(title);
    expect(compact?.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getAllByRole("link", { name: "Choose ledger" }).length).toBeGreaterThan(0);
  },
);

test("sheet uses a native modal, named close action, Escape callback and restored focus", () => {
  const show = vi.fn(function (this: HTMLDialogElement) {
    this.open = true;
  });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: show,
  });
  const close = vi.fn(function (this: HTMLDialogElement) {
    this.open = false;
  });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: close });
  const onClose = vi.fn();
  const trigger = document.createElement("button");
  document.body.append(trigger);
  trigger.focus();
  const root = render(
    <Sheet open title="Filters" onClose={onClose}>
      <Input aria-label="From date" />
    </Sheet>,
  );
  const dialog = screen.getByRole("dialog", { name: "Filters" });
  expect(show).toHaveBeenCalledOnce();
  fireEvent(dialog, new Event("cancel", { bubbles: true, cancelable: true }));
  expect(onClose).toHaveBeenCalledOnce();
  root.rerender(
    <Sheet open={false} title="Filters" onClose={onClose}>
      <Input aria-label="From date" />
    </Sheet>,
  );
  expect(close).toHaveBeenCalledOnce();
  expect(document.activeElement).toBe(trigger);
  trigger.remove();
});

test.each(["dialog", "sheet"] as const)(
  "%s wraps Tab and Shift+Tab within rendered, enabled controls",
  (presentation) => {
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
    // jsdom has no layout; supply rendered rectangles while testing focus and key events.
    vi.spyOn(HTMLElement.prototype, "getClientRects").mockReturnValue({ length: 1 } as DOMRectList);
    const Component = presentation === "dialog" ? Dialog : Sheet;
    const onKeyDown = vi.fn();
    render(
      <Component open title="Keyboard controls" onClose={() => {}} onKeyDown={onKeyDown}>
        <Input aria-label="Middle control" />
        <Button aria-disabled>Last control</Button>
        <Button disabled>Disabled control</Button>
        <Button tabIndex={-1}>Programmatic control</Button>
        <div hidden>
          <Button>Hidden control</Button>
        </div>
      </Component>,
    );
    const first = screen.getByRole("button", { name: "Close dialog" });
    const last = screen.getByRole("button", { name: "Last control" });
    last.focus();
    const forward = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    fireEvent(last, forward);
    expect(forward.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(first);
    const backward = new KeyboardEvent("keydown", {
      key: "Tab",
      shiftKey: true,
      bubbles: true,
      cancelable: true,
    });
    fireEvent(first, backward);
    expect(backward.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(last);
    expect(onKeyDown).toHaveBeenCalledTimes(2);
    const middle = screen.getByLabelText("Middle control");
    middle.focus();
    const interior = new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true });
    fireEvent(middle, interior);
    expect(interior.defaultPrevented).toBe(false);
  },
);

test("Receipts compact title preserves names in the fluid tab order", () => {
  render(
    <AppShell activePath="/evidence" ledgerName="Synthetic" accountAction={null}>
      Receipts page
    </AppShell>,
  );
  expect(document.querySelector(".top-bar-compact-title")?.textContent).toBe("Receipts");
  for (const [selector, expected] of [
    [".tab-bar", ["Add receipt", "History", "Reports", "Account"]],
    [
      ".desktop-navigation",
      ["Today", "History", "Reports", "Receipts", "Claims", "Targets", "Learned"],
    ],
  ] as const) {
    const links = Array.from(document.querySelectorAll(`${selector} a`));
    expect(links.map((a) => a.textContent?.trim())).toEqual(expected);
  }
});

test("the top-left ledger link goes home once a ledger is open", () => {
  render(
    <AppShell ledgerName="Personal" activePath="/transactions" accountAction={null}>
      <p>Content</p>
    </AppShell>,
  );
  const home = screen.getByRole("link", { name: "Home, Personal" });
  expect(home.getAttribute("href")).toBe("/");
  expect(home.textContent).not.toContain("⌄");
});
