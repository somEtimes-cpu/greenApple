import {
  actor,
  expect,
  mockMe,
  observeErrors,
  OAUTH_CODE,
  provider,
  PROVIDER,
  test,
  type MfaFixture,
} from "./auth-support";

// Supabase's /authorize is faked: no Google, no real account. The browser still makes
// the real top-level round trip and the app exchanges the code with its PKCE verifier.
const factor: MfaFixture = {
  id: "00000000-0000-4000-8000-000000000101",
  friendly_name: "Authenticator app",
  factor_type: "totp",
  status: "verified",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

test("Continue with Google returns through the callback, then asks for the authenticator code", async ({
  context,
  page,
}) => {
  const auth = await provider(context, { ...actor, factors: [factor] });
  const backend = await mockMe(context, auth);
  await context.route("**/api/v1/me/mfa", (route) => route.fulfill({ status: 204 }));
  const errors = observeErrors(page, () => [...auth.issuedTokens, OAUTH_CODE]);
  await page.goto("/login");
  const google = page.getByRole("button", { name: "Continue with Google" });
  await google.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("form", { name: "Verify authenticator" })).toBeVisible();
  const [authorize] = auth.oauth.authorize;
  expect(auth.oauth.authorize).toHaveLength(1);
  expect(authorize.origin).toBe(PROVIDER);
  expect(authorize.searchParams.get("provider")).toBe("google");
  expect(authorize.searchParams.get("redirect_to")).toBe("http://127.0.0.1:3103/auth/callback");
  expect(authorize.searchParams.get("code_challenge_method")).toBe("s256");
  expect(auth.calls.exchange).toBe(1);
  expect(auth.oauth.verifierCorrect).toBe(true);
  expect(auth.calls.login).toBe(0);
  // The one-time code is gone from the address bar, and nothing private loaded before aal2.
  expect(new URL(page.url()).search).toBe("");
  expect(backend.calls).toBe(0);
  await page.getByRole("textbox", { name: "Authenticator code", exact: true }).fill("123456");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect(page.locator(".top-bar-ledger, .desktop-navigation").first()).toBeVisible();
  expect(new URL(page.url()).pathname).not.toBe("/auth/callback");
  expect(auth.mfa.verify).toBe(1);
  expect(backend.bearerCorrect).toBe(true);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("a Google account Supabase won't sign up sees the invite-only message", async ({
  context,
  page,
}) => {
  const auth = await provider(context);
  const backend = await mockMe(context, auth);
  const errors = observeErrors(page);
  auth.oauth.error =
    "error=access_denied&error_code=signup_disabled&error_description=provider-private-error-sentinel";
  await page.goto("/login");
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText(
    "This app is invite-only. Ask the person who runs it for access.",
  );
  await expect(page.getByRole("button", { name: "Continue with Google" })).toBeEnabled();
  await expect(page.getByText("provider-private-error-sentinel")).toHaveCount(0);
  expect(new URL(page.url()).search + new URL(page.url()).hash).toBe("");
  expect(auth.calls.exchange).toBe(0);
  expect(backend.calls).toBe(0);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("a cancelled Google sign-in can be retried with the password form", async ({
  context,
  page,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  auth.oauth.error = "error=access_denied&error_description=provider-private-error-sentinel";
  await page.goto("/login");
  await page.getByRole("button", { name: "Continue with Google" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toHaveText(
    "Google sign-in didn’t finish. Try again.",
  );
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await expect(page.getByLabel("Email")).toBeEditable();
  expect(auth.calls.exchange).toBe(0);
});
