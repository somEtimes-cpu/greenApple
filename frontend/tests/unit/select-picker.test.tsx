import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { SelectPickerScope } from "../../components/ui/select-picker";

afterEach(cleanup);

function mount() {
  const onChange = vi.fn();
  function Form() {
    const [value, setValue] = useState("out");
    return (
      <form>
        <label htmlFor="direction">Direction</label>
        <select
          id="direction"
          value={value}
          onChange={(event) => {
            onChange(event.target.value);
            setValue(event.target.value);
          }}
        >
          <option value="">All directions</option>
          <option value="out">Money out</option>
          <option value="blocked" disabled>
            Blocked
          </option>
          <option value="in">Money in</option>
        </select>
        <button type="button">Elsewhere</button>
      </form>
    );
  }
  render(
    <>
      <SelectPickerScope />
      <Form />
    </>,
  );
  const select = screen.getByRole("combobox", { name: "Direction" }) as HTMLSelectElement;
  return { onChange, select };
}

const list = () => screen.getByRole("listbox");
const option = (name: string) => within(list()).getByRole("option", { name });
const active = () =>
  document.getElementById(list().getAttribute("aria-activedescendant") ?? "")?.textContent;

function click(element: Element, pointerType = "mouse") {
  fireEvent.pointerDown(element, { pointerType });
  return fireEvent.mouseDown(element, { button: 0 });
}

test("a mouse click opens the styled list instead of the native menu", () => {
  const { select } = mount();
  expect(click(select)).toBe(false); // default prevented: no native menu
  expect(list().getAttribute("aria-label")).toBe("Direction");
  expect(select.getAttribute("aria-expanded")).toBe("true");
  expect(select.getAttribute("aria-controls")).toBe(list().id);
  expect(document.activeElement).toBe(list());
  expect(
    within(list())
      .getAllByRole("option")
      .map((item) => item.textContent),
  ).toEqual(["All directions", "Money out", "Blocked", "Money in"]);
  expect(option("Money out").getAttribute("aria-selected")).toBe("true");
  expect(option("Blocked").getAttribute("aria-disabled")).toBe("true");

  click(select);
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(select.hasAttribute("aria-expanded")).toBe(false);
});

test("picking an option fires a real change and returns focus", () => {
  const { select, onChange } = mount();
  click(select);
  fireEvent.click(option("Money in"));
  expect(onChange).toHaveBeenCalledExactlyOnceWith("in");
  expect(select.value).toBe("in");
  expect(document.activeElement).toBe(select);
  expect(screen.queryByRole("listbox")).toBeNull();

  click(select);
  fireEvent.click(option("Blocked"));
  expect(list()).toBeTruthy();
  expect(onChange).toHaveBeenCalledOnce();
});

test("the keyboard opens, moves past disabled options, picks and cancels", () => {
  const { select, onChange } = mount();
  select.focus();
  fireEvent.keyDown(select, { key: " " });
  expect(active()).toBe("Money out");
  fireEvent.keyDown(list(), { key: "ArrowDown" });
  expect(active()).toBe("Money in");
  fireEvent.keyDown(list(), { key: "Home" });
  expect(active()).toBe("All directions");
  fireEvent.keyDown(list(), { key: "m" });
  expect(active()).toBe("Money out");
  fireEvent.keyDown(list(), { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(document.activeElement).toBe(select);
  expect(onChange).not.toHaveBeenCalled();

  // F4 and Alt+ArrowDown open the native menu on Windows and Linux.
  expect(fireEvent.keyDown(select, { key: "F4" })).toBe(false);
  expect(list()).toBeTruthy();
  fireEvent.keyDown(list(), { key: "Escape" });
  expect(fireEvent.keyDown(select, { key: "ArrowDown", altKey: true })).toBe(false);
  expect(list()).toBeTruthy();
  fireEvent.keyDown(list(), { key: "Escape" });

  fireEvent.keyDown(select, { key: "ArrowDown" });
  fireEvent.keyDown(list(), { key: "End" });
  fireEvent.keyDown(list(), { key: "Enter" });
  expect(onChange).toHaveBeenCalledExactlyOnceWith("in");
});

test("touch keeps the native picker and an outside press closes the list", () => {
  const { select } = mount();
  expect(click(select, "touch")).toBe(true);
  expect(screen.queryByRole("listbox")).toBeNull();

  click(select);
  expect(list()).toBeTruthy();
  fireEvent.pointerDown(screen.getByRole("button", { name: "Elsewhere" }), {
    pointerType: "mouse",
  });
  expect(screen.queryByRole("listbox")).toBeNull();
});
