import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NextRequest } from "next/server";
import { afterEach, expect, test, vi } from "vitest";
import { motionRootCSS } from "../../lib/motion";

const requestHeaders = vi.hoisted(() => ({ current: new Headers() }));
vi.mock("next/headers", () => ({ headers: async () => requestHeaders.current }));
vi.mock("../../app/auth-provider", () => ({
  AuthProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("../../features/transactions/workspace", () => ({
  TransactionWorkspaceProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("../../features/reports/provider", () => ({
  MonthlyReportProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("../../features/targets/provider", () => ({
  MonthlyTargetProvider: ({ children }: { children: ReactNode }) => children,
}));
vi.mock("../../features/evidence/receipt-track", () => ({ ReceiptTrackScope: () => null }));
vi.mock("../../features/transactions/motion-scope", () => ({ TransactionMotionScope: () => null }));
vi.mock("../../components/ui/rolling-money-scope", () => ({ RollingMoneyScope: () => null }));
vi.mock("../../lib/navigation-transition", () => ({
  NavigationTransitionProvider: ({ children }: { children: ReactNode }) => children,
}));
afterEach(() => vi.unstubAllEnvs());

test("root motion variables are server rendered in a style authorized by the proxy nonce", async () => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  const { proxy } = await import("../../proxy");
  const response = proxy(new NextRequest("http://localhost/login"));
  const nonce = response.headers.get("x-middleware-request-x-nonce")!;
  requestHeaders.current.set("x-nonce", nonce);
  const { default: RootLayout } = await import("../../app/layout");
  const html = renderToStaticMarkup(await RootLayout({ children: <main>Neutral</main> }));
  const doc = new DOMParser().parseFromString(html, "text/html");
  const styles = doc.querySelectorAll("style#motion-tokens");
  expect(styles).toHaveLength(1);
  expect(styles[0].textContent).toBe(motionRootCSS);
  expect(styles[0].getAttribute("nonce")).toBe(nonce);
  expect(response.headers.get("Content-Security-Policy")).toContain(
    `style-src 'self' 'nonce-${nonce}'`,
  );
  expect(response.headers.get("Content-Security-Policy")).not.toContain("unsafe-inline");
  expect(doc.documentElement.hasAttribute("style")).toBe(false);
  expect(html).not.toContain("Geist");
});
