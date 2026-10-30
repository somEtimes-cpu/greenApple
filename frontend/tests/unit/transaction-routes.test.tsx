import { cleanup, render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { afterEach, expect, test, vi } from "vitest";
import RootLayout from "../../app/layout";
import Home from "../../app/page";
import { config } from "../../proxy";
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/transactions",
}));
vi.mock("next/headers", () => ({
  headers: async () => new Headers({ "x-nonce": "synthetic-nonce" }),
}));
vi.mock("next/font/google", () => ({ Geist_Mono: () => ({ variable: "synthetic-geist" }) }));
afterEach(cleanup);
test("private paths explicitly receive the existing nonce CSP", () => {
  expect(config.matcher.includes("/transactions/:path*")).toBe(true);
});
test("root server output stays neutral under one shared workspace", async () => {
  const html = renderToString(await RootLayout({ children: <Home /> }));
  expect(
    html.includes("Connecting securely…") &&
      !html.includes("allocations") &&
      !html.includes("Manual transaction"),
  ).toBe(true);
});
test("malformed transaction route is unavailable before feature mounting", async () => {
  const { default: DetailPage } = await import("../../app/transactions/[id]/page");
  render(await DetailPage({ params: Promise.resolve({ id: "foreign-non-uuid" }) }));
  expect(
    screen.getByText("Transaction unavailable.") !== null &&
      screen.queryByText("Loading transaction…") === null,
  ).toBe(true);
});
