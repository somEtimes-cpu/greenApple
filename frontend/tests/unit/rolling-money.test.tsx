import { readFileSync } from "node:fs";
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RollingMoney, purgeRollingMoney } from "../../components/ui/rolling-money";
import { RollingMoneyScope } from "../../components/ui/rolling-money-scope";
import { formatMoney } from "../../components/ui/format-money";
import { springLinear, springSettle, springs } from "../../lib/motion";

const scope = vi.hoisted(() => ({ subscribe: vi.fn() }));
vi.mock("../../features/transactions/workspace", () => ({ useWorkspaceScope: () => scope }));
const animate = vi.fn();
const cancel = vi.fn();
let reduce = false;
let preferenceChanged: () => void;

beforeEach(() => {
  reduce = false;
  vi.stubGlobal("matchMedia", () => ({
    get matches() {
      return reduce;
    },
    addEventListener: (_: string, callback: () => void) => {
      preferenceChanged = callback;
    },
    removeEventListener: vi.fn(),
  }));
  animate.mockReset().mockReturnValue({ cancel });
  cancel.mockReset();
  Object.defineProperty(Element.prototype, "animate", { configurable: true, value: animate });
});

afterEach(() => {
  cleanup();
  purgeRollingMoney();
  Reflect.deleteProperty(Element.prototype, "animate");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function money(amount: string, memoryKey = "net") {
  return <RollingMoney memoryKey={memoryKey} amount={amount} currency="USD" signed />;
}

test("long exact figures permit line breaks between character cells", () => {
  const css = readFileSync("app/globals.css", "utf8");
  const style = document.createElement("style");
  style.textContent = css.match(
    /\.rolling-money,[\s\S]*?\.rolling-money-character\s*\{[^}]*\}/,
  )![0];
  document.head.append(style);
  try {
    render(money("9999999999999999999999999999999999.9999"));
    const figure = screen.getByRole("img");
    for (const element of [figure, figure.querySelector(".rolling-money-visual")!]) {
      const computed = getComputedStyle(element);
      expect(computed.display).toBe("inline");
      expect(computed.whiteSpace).toBe("normal");
      expect(computed.overflowWrap).toBe("anywhere");
    }
    expect(getComputedStyle(figure.querySelector(".rolling-money-character")!).display).toBe(
      "inline-block",
    );
  } finally {
    style.remove();
  }
});

test.each(["9999999999.99", "9999999999999999999999999999999999.9999", "-0.0001", "0.0000"])(
  "first render and accessible name are the exact final %s, with decorative strips",
  (amount) => {
    render(money(amount));
    const final = formatMoney(amount, "USD", undefined, true);
    const figure = screen.getByRole("img", { name: final });
    expect(figure.textContent).toBe(final);
    expect(figure.querySelector(".rolling-money-visual")?.getAttribute("aria-hidden")).toBe("true");
    expect(
      Array.from(figure.querySelectorAll("[data-character]"))
        .map((e) => e.getAttribute("data-character"))
        .join(""),
    ).toBe(final);
    expect(animate).not.toHaveBeenCalled();
  },
);

test("same-shape changes roll from previous digits, stagger right to left and expose the final name immediately", () => {
  const view = render(money("12.34"));
  view.rerender(money("56.78"));
  expect(screen.getByRole("img", { name: "+$56.78" })).toBeTruthy();
  expect(animate).toHaveBeenCalledTimes(4);
  expect(animate.mock.calls[0][0]).toEqual([
    { transform: "translateY(-10%)" },
    { transform: "translateY(-50%)" },
  ]);
  const options = animate.mock.calls.map((call) => call[1]);
  expect(options[0].duration).toBe(springSettle(springs.gentle) * 1000);
  expect(options[0].easing).toBe(springLinear(springs.gentle));
  expect(options.map((option) => option.delay)).toEqual(
    [...options].map((option) => option.delay).sort((a, b) => b - a),
  );
  expect(options.at(-1).delay).toBe(0);
  view.unmount();
  expect(cancel).toHaveBeenCalledTimes(4);
});

test("shape changes, unchanged strings and reduced motion swap without rolling", () => {
  const view = render(money("9.99"));
  view.rerender(money("10.00"));
  view.rerender(money("-10.00"));
  view.rerender(money("-10.00"));
  reduce = true;
  view.rerender(money("-20.00"));
  expect(screen.getByRole("img", { name: "-$20.00" })).toBeTruthy();
  expect(animate).not.toHaveBeenCalled();
});

test("remembered strings survive remounts per key, while purge removes them", () => {
  render(money("12.34")).unmount();
  render(money("56.78", "other")).unmount();
  expect(animate).not.toHaveBeenCalled();
  render(money("56.78")).unmount();
  expect(animate).toHaveBeenCalledTimes(4);
  animate.mockClear();
  purgeRollingMoney();
  render(money("12.34"));
  expect(animate).not.toHaveBeenCalled();
});

test("enabling reduced motion cancels running strips immediately", () => {
  const view = render(money("12.34"));
  view.rerender(money("56.78"));
  reduce = true;
  act(() => preferenceChanged());
  expect(cancel).toHaveBeenCalledTimes(4);
  expect(screen.getByRole("img", { name: "+$56.78" })).toBeTruthy();
});

test("scope notifications synchronously purge memory on session or ledger loss and replacement", () => {
  let changed!: () => void;
  const unsubscribe = vi.fn();
  scope.subscribe.mockImplementation((callback) => {
    changed = callback;
    return unsubscribe;
  });
  const boundary = render(<RollingMoneyScope />);
  render(money("12.34")).unmount();
  act(() => changed());
  render(money("56.78")).unmount();
  expect(animate).not.toHaveBeenCalled();
  boundary.unmount();
  expect(unsubscribe).toHaveBeenCalledOnce();
  render(money("12.34"));
  expect(animate).not.toHaveBeenCalled();
});
