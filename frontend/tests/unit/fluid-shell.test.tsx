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
  "/reports",
  "/evidence",
  "/reimbursements",
  "/targets",
  "/learned",
];
const phoneTabs = ["/evidence", "/transactions", "/reports", "/account"];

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
    ).toEqual(phoneTabs);
    for (const surface of [desktop, phone]) {
      const receipts = surface === phone ? "Add receipt" : "Receipts";
      expect(within(surface).getByRole("link", { name: `${receipts}, 3 to review` })).toBeTruthy();
      const active = surface.querySelector('[aria-current="page"]');
      expect(active?.getAttribute("href") ?? null).toBe(
        surface === phone && !phoneTabs.includes(activePath) ? null : activePath,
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

test("the account menu stays open for a click that moves no focus and closes on outside input", () => {
  render(
    <AppShell activePath="/transactions" accountAction={<button>Sign out</button>}>
      <button>Outside</button>
    </AppShell>,
  );
  const menu = document.querySelector(".account-menu") as HTMLDetailsElement;
  const summary = screen.getByRole("button", { name: "Account" });
  menu.open = true;
  // Safari: clicking a menu link blurs the summary without focusing the link.
  fireEvent.blur(summary, { relatedTarget: null });
  expect(menu.open).toBe(true);
  fireEvent.pointerDown(within(menu).getByRole("link", { name: "Learned" }));
  expect(menu.open).toBe(true);
  fireEvent.blur(summary, { relatedTarget: screen.getByRole("button", { name: "Outside" }) });
  expect(menu.open).toBe(false);
  menu.open = true;
  fireEvent.pointerDown(screen.getByRole("button", { name: "Outside" }));
  expect(menu.open).toBe(false);
});

test.each([
  ["/", false],
  ["/transactions/abc", false],
  ["/reimbursements", true],
  ["/reimbursements/abc", true],
  ["/targets", true],
  ["/learned", true],
])("sidebar folds occasional pages under More, open only on one of them (%s)", (path, open) => {
  render(
    <AppShell activePath={path} accountAction={<button>Sign out</button>}>
      <p>content</p>
    </AppShell>,
  );
  const more = document.querySelector<HTMLDetailsElement>(".desktop-navigation .navigation-more")!;
  expect(more.open).toBe(open);
  expect(more.querySelector("summary")?.textContent).toBe("More");
  expect(
    [...more.querySelectorAll("a")].map((link) => [link.textContent, link.getAttribute("href")]),
  ).toEqual([
    ["Claims", "/reimbursements"],
    ["Targets", "/targets"],
    ["Learned", "/learned"],
  ]);
});
