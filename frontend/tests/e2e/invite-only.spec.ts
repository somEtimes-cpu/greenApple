import {
  actor,
  assertPrivateValuesAbsent,
  expect,
  login,
  mockMe,
  observeErrors,
  provider,
  test,
} from "./auth-support";

test("invite-only login stays blocked without data requests and can sign out", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  const errors = observeErrors(page, () => [...auth.issuedTokens]);
  let dataRequests = 0;
  await context.route("**/api/v1/**", async (route) => {
    dataRequests += 1;
    await route.abort();
  });
  const backend = await mockMe(context, auth);
  backend.status = 403;
  backend.code = "not_invited";
  await page.clock.install();
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toContainText(
    "This app is invite-only",
  );
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(0);
  await expect(page.locator(".top-bar-ledger")).toHaveCount(0);
  await page.clock.fastForward(60_000);
  expect(backend.calls).toBe(1);
  expect(dataRequests).toBe(0);
  expect(auth.calls.refresh).toBe(0);
  await assertPrivateValuesAbsent(page, [actor.displayName, actor.ledgerName, auth.token]);
  await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeInViewport();
  await expect(page.getByRole("button", { name: "Sign out", exact: true })).toBeInViewport();
  await page.getByRole("button", { name: "Sign out", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  expect(auth.calls.logout).toBe(1);
  expect(backend.calls).toBe(1);
  expect(dataRequests).toBe(0);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});
