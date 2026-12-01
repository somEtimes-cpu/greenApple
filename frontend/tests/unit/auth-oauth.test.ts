import { expect, test } from "vitest";
import { readOAuthCallback } from "../../lib/auth/oauth";

const base = "https://app.example.invalid/auth/callback";

test("a PKCE code in the query is the only success", () => {
  expect(readOAuthCallback(`${base}?code=8f2c6a1e-2b7d-4c55-9a3e-0d8f3b1c2a4e`)).toEqual({
    code: "8f2c6a1e-2b7d-4c55-9a3e-0d8f3b1c2a4e",
  });
  // Implicit-flow tokens in the fragment are never accepted.
  expect(readOAuthCallback(`${base}#access_token=synthetic&refresh_token=synthetic`)).toEqual({
    failure: "oauth_failed",
  });
  expect(readOAuthCallback(base)).toEqual({ failure: "oauth_failed" });
  expect(readOAuthCallback(`${base}?code=${encodeURIComponent("a b<c>")}`)).toEqual({
    failure: "oauth_failed",
  });
});

test("Supabase errors map to plain outcomes without trusting the description", () => {
  const disabled =
    "error=access_denied&error_code=signup_disabled&error_description=Signups+not+allowed";
  expect(readOAuthCallback(`${base}?${disabled}#${disabled}&sb=`)).toEqual({
    failure: "oauth_not_invited",
  });
  expect(readOAuthCallback(`${base}#${disabled}`)).toEqual({ failure: "oauth_not_invited" });
  expect(
    readOAuthCallback(`${base}?error=access_denied&error_description=signup_disabled`),
  ).toEqual({ failure: "oauth_failed" });
  // An error wins over a code that arrives with it.
  expect(readOAuthCallback(`${base}?code=synthetic&error=server_error`)).toEqual({
    failure: "oauth_failed",
  });
});
