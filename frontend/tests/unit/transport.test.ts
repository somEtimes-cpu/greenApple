import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { NextRequest } from "next/server";

beforeEach(() => {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
  vi.stubEnv("GREENAPPLE_BACKEND_ORIGIN", "http://127.0.0.1:8103");
});
afterEach(() => vi.unstubAllEnvs());

test.each([
  "https://api.example.invalid",
  "http://127.0.0.1:8103",
  "http://backend:8000",
  "http://192.168.1.2:8000",
  "http://172.16.0.2:8000",
  "http://10.1.2.3:8000",
])("fixed approved upstream produces only the API prefix rewrite (%s)", async (origin) => {
  vi.stubEnv("GREENAPPLE_BACKEND_ORIGIN", origin);
  const { default: config } = await import("../../next.config");
  expect(await config.rewrites?.()).toEqual([
    { source: "/api/v1/:path*", destination: `${origin}/api/v1/:path*` },
  ]);
});

test.each([
  undefined,
  "http://api.example.invalid",
  "http://172.32.0.2",
  "https://private-sentinel@example.invalid",
  "https://example.invalid/path",
  "https://example.invalid?",
  "https://example.invalid#",
  "https://example.invalid/\n",
  "//example.invalid",
])("bad upstream fails with a fixed cause-free message", async (value) => {
  vi.stubEnv("GREENAPPLE_BACKEND_ORIGIN", value);
  await expect(import("../../next.config")).rejects.toThrow("backend_configuration_invalid");
});

test("missing public config fails before build", async () => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", undefined);
  await expect(import("../../next.config")).rejects.toThrow("auth_configuration_invalid");
});

test("upstream transport allows the bounded evidence body and slow-connection upload duration", async () => {
  const { default: config } = await import("../../next.config");
  expect(config.experimental?.proxyTimeout).toBe(8 * 60_000);
  expect(config.experimental?.proxyClientMaxBodySize).toBe(100 * 1024 * 1024 + 64 * 1024);
});

test("production nonce policy is fresh, restricted and supplied to rendering", async () => {
  vi.stubEnv("NODE_ENV", "production");
  const { proxy, config } = await import("../../proxy");
  const first = proxy(new NextRequest("http://localhost/login"));
  const second = proxy(new NextRequest("http://localhost/login"));
  const policy = first.headers.get("Content-Security-Policy")!;
  expect(policy).toContain("'strict-dynamic'");
  expect(policy).toContain("'nonce-");
  expect(policy).not.toContain("unsafe-inline");
  expect(policy).not.toContain("unsafe-eval");
  expect(policy).toContain("connect-src 'self' https://synthetic.supabase.co");
  expect(policy).toContain("img-src 'self' data: blob:");
  expect(policy.split(";").filter((directive) => directive.includes("blob:")).length).toBe(1);
  expect(policy).toContain("object-src 'none'");
  expect(policy).toContain("base-uri 'none'");
  expect(policy).toContain("frame-ancestors 'none'");
  expect(first.headers.get("x-middleware-request-content-security-policy")).toBe(policy);
  expect(second.headers.get("Content-Security-Policy") === policy).toBe(false);
  expect(config.matcher).toEqual([
    "/",
    "/login",
    "/auth/callback",
    "/transactions/:path*",
    "/reports/:path*",
    "/targets/:path*",
    "/learned/:path*",
    "/reimbursements/:path*",
    "/evidence/:path*",
  ]);
});
