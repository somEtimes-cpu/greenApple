import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import Home from "../../app/page";
import { TransactionWorkspaceProvider } from "../../features/transactions/workspace";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn() }),
}));

afterEach(cleanup);

test("renders only the neutral account bootstrap before client session restoration", () => {
  render(
    <TransactionWorkspaceProvider>
      <Home />
    </TransactionWorkspaceProvider>,
  );
  expect(screen.getByRole("main")).toBeDefined();
  expect(
    screen.getByRole("heading", {
      level: 1,
      name: "Personal Expense Intelligence",
    }),
  ).toBeDefined();
  expect(screen.getByRole("status").textContent).toBe("Connecting securely…");
  expect(screen.queryByRole("list", { name: "Ledgers" })).toBeNull();
});
