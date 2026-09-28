import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import Home from "../../app/page";

afterEach(cleanup);

test("renders the foundation shell with an accessible heading and honest status", () => {
  render(<Home />);
  expect(screen.getByRole("main")).toBeDefined();
  expect(screen.getByRole("heading", {
    level: 1,
    name: "Personal Expense Intelligence",
  })).toBeDefined();
  expect(screen.getByText("The application is under development.")).toBeDefined();
});
