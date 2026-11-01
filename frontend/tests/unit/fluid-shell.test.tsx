import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { afterEach, expect, test, vi } from "vitest";
import { AppShell } from "../../components/app-shell";
import { navigationTransitionTypes } from "../../components/ui/navigation";

const navigate = vi.hoisted(() => vi.fn());
vi.mock("../../lib/navigation-transition", () => ({ useNavigationTransition: () => navigate }));
vi.mock("next/link", () => ({ default: (props: ComponentProps<"a">) => <a {...props} /> }));
afterEach(() => {
  cleanup();
  navigate.mockClear();
});
const routes = [
  "/",
  "/transactions",
  "/evidence",
  "/reports",
  "/reimbursements",
  "/learned",
  "/targets",
];

test("all tab pairs follow the approved order, including nested routes and neutral same-tab links", () => {
  for (const [from, path] of routes.entries()) {
    for (const [to, href] of routes.entries()) {
      expect(navigationTransitionTypes(path, href)).toEqual(
        to === from ? [] : [to > from ? "nav-forward" : "nav-back"],
      );
    }
  }
  expect(navigationTransitionTypes("/transactions/id/edit", "/reports")).toEqual(["nav-forward"]);
  expect(navigationTransitionTypes("/targets", "/transactions/new")).toEqual(["nav-back"]);
});

test.each(routes)(
  "shell has ordered destinations, exact names and one active lens per surface on %s",
  (activePath) => {
    render(
      <AppShell activePath={activePath} accountAction={<button>Sign out</button>} reviewCount={3}>
        <h1>Content</h1>
      </AppShell>,
    );
    const desktop = document.querySelector(".desktop-navigation") as HTMLElement;
    const phone = document.querySelector(".tab-bar") as HTMLElement;
    expect(
      within(desktop)
        .getAllByRole("link")
        .map((a) => a.getAttribute("href")),
    ).toEqual(routes);
    expect(
      within(phone)
        .getAllByRole("link")
        .map((a) => a.getAttribute("href")),
    ).toEqual(routes.slice(0, 4));
    for (const surface of [desktop, phone]) {
      expect(within(surface).getByRole("link", { name: "Receipts, 3 to review" })).toBeTruthy();
      const active = surface.querySelector('[aria-current="page"]');
      expect(active?.getAttribute("href") ?? null).toBe(
        surface === phone && !routes.slice(0, 4).includes(activePath) ? null : activePath,
      );
      expect(surface.querySelectorAll(".navigation-lens")).toHaveLength(active ? 1 : 0);
      expect(active?.querySelector(".navigation-lens")?.getAttribute("aria-hidden") ?? null).toBe(
        active ? "true" : null,
      );
    }
    for (const link of document.querySelectorAll<HTMLAnchorElement>('a[href^="/"]')) {
      const href = link.getAttribute("href")!;
      const [type] = navigationTransitionTypes(activePath, href);
      expect(fireEvent.click(link)).toBe(false);
      expect(navigate).toHaveBeenLastCalledWith(
        href,
        type === "nav-forward" ? "forward" : type === "nav-back" ? "back" : undefined,
      );
    }
    const account = screen.getByRole("button", { name: "Account" });
    fireEvent.click(account);
    const target = within(account.parentElement!).getByRole("link", { name: "Targets" });
    expect(target.getAttribute("href")).toBe("/targets");
    expect(target.getAttribute("aria-current")).toBe(activePath === "/targets" ? "page" : null);
    expect(document.querySelector(".side-nav")).toBeNull();
    expect(screen.getAllByRole("main")).toHaveLength(1);
  },
);
