import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { MonthSwitcher } from "../../components/ui/month-switcher";

afterEach(cleanup);

function mount(value = "2026-09", blocked = false, error: string | null = null) {
  const onChange = vi.fn();
  const submit = vi.fn((event) => event.preventDefault());
  render(
    <form onSubmit={submit}>
      <MonthSwitcher
        id="report-month"
        value={value}
        blocked={blocked}
        error={error}
        onChange={onChange}
      />
    </form>,
  );
  return { onChange, submit };
}

test.each([
  ["2026-01", "Previous month", "2025-12"],
  ["2026-12", "Next month", "2027-01"],
  ["0001-02", "Previous month", "0001-01"],
  ["9999-11", "Next month", "9999-12"],
])("%s %s steps once without submitting", (value, name, expected) => {
  const { onChange, submit } = mount(value);
  const button = screen.getByRole("button", { name });
  fireEvent.click(button);
  expect(onChange).toHaveBeenCalledExactlyOnceWith(expected);
  expect(submit).not.toHaveBeenCalled();
  expect(button.getAttribute("type")).toBe("button");
});

test.each([
  ["0001-01", "Previous month"],
  ["9999-12", "Next month"],
  ["", "Previous month"],
  ["", "Next month"],
  ["0000-01", "Previous month"],
  ["2026-13", "Next month"],
  ["2026-1", "Previous month"],
  ["invalid", "Next month"],
  ["2026-09\n", "Next month"],
])("%s guards %s while retaining focus", (value, name) => {
  const { onChange } = mount(value);
  const button = screen.getByRole("button", { name });
  button.focus();
  fireEvent.click(button);
  expect(button.getAttribute("aria-disabled")).toBe("true");
  expect((button as HTMLButtonElement).disabled).toBe(false);
  expect(document.activeElement).toBe(button);
  expect(onChange).not.toHaveBeenCalled();
});

test("cooldown guards both arrows but leaves the controlled native input editable", () => {
  const { onChange } = mount("2026-09", true);
  for (const name of ["Previous month", "Next month"])
    fireEvent.click(screen.getByRole("button", { name }));
  expect(onChange).not.toHaveBeenCalled();
  const input = screen.getByLabelText("Month", { exact: true }) as HTMLInputElement;
  fireEvent.change(input, { target: { value: "2026-11" } });
  expect(onChange).toHaveBeenCalledExactlyOnceWith("2026-11");
  expect(input.value).toBe("2026-09");
  expect(input.disabled).toBe(false);
});

test("preserves Month identity, native bounds and the described error", () => {
  mount("", false, "Enter a valid month.");
  const input = screen.getByLabelText("Month", { exact: true });
  expect(input.id).toBe("report-month");
  expect(input.getAttribute("type")).toBe("month");
  expect(input.getAttribute("min")).toBe("0001-01");
  expect(input.getAttribute("max")).toBe("9999-12");
  expect(input.getAttribute("aria-invalid")).toBe("true");
  expect(input.getAttribute("aria-describedby")).toBe("report-month-error");
  expect(document.getElementById("report-month-error")?.textContent).toBe("Enter a valid month.");
});
