import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { readPublicAuthConfig } from "../../lib/auth/config";

beforeEach(() => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://synthetic.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", "sb_publishable_synthetic_test_only");
});
afterEach(() => vi.unstubAllEnvs());

test.each(["http://localhost:54321", "http://127.0.0.1:54321", "http://[::1]:54321"])(
  "production rejects HTTP even on loopback (case %#)",
  (url) => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", url);
    expect(() => readPublicAuthConfig()).toThrow("auth_configuration_requires_https");
  },
);

test.each(["development", "test", "production"])("HTTPS works in %s", (environment) => {
  vi.stubEnv("NODE_ENV", environment);
  expect(readPublicAuthConfig().url).toBe("https://synthetic.supabase.co");
});

test("accepts publishable configuration and loopback HTTP only", () => {
  expect(readPublicAuthConfig().url).toBe("https://synthetic.supabase.co");
  for (const url of ["http://localhost:54321", "http://127.0.0.1:54321", "http://[::1]:54321"]) {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", url);
    expect(readPublicAuthConfig().url).toBe(url);
  }
});

test.each([
  "",
  "not a url",
  "http://synthetic.supabase.co",
  "ftp://localhost",
  "https://private-sentinel@synthetic.supabase.co",
  "https://synthetic.supabase.co?private-sentinel",
  "https://synthetic.supabase.co#private-sentinel",
  "https://synthetic.supabase.co/other",
  "https://synthetic.supabase.co/?",
])("rejects malformed provider URL without echo (case %#)", (url) => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", url);
  expect(() => readPublicAuthConfig()).toThrow("auth_configuration_invalid");
});

test.each([
  "",
  "sb_secret_private-sentinel",
  "eyJhbGciOiJIUzI1NiJ9.private-sentinel.signature",
  "sb_publishable_",
  "sb_publishable_private sentinel",
])("rejects missing or non-publishable key without echo (case %#)", (key) => {
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY", key);
  expect(() => readPublicAuthConfig()).toThrow("auth_configuration_invalid");
});
