import { readFileSync } from "node:fs";
import {
  signOutFromAccount,
  assertPrivateValuesAbsent,
  expect,
  gate,
  login,
  observeErrors,
  PASSWORD,
  provider,
  test,
  type Actor,
} from "../e2e/auth-support";
import { MeResponseSchema } from "../../lib/me";

type Fixture = {
  provider: string;
  clock: number;
  projects: Record<
    string,
    {
      actors: Actor[];
      roles: { token: string; editorToken: string; shared: string; owned: string; foreign: string };
    }
  >;
};
function fixture(): Fixture {
  const path = process.env.GREENAPPLE_BROWSER_FIXTURE_PATH;
  if (!path) throw new Error("private_fixture_required");
  try {
    return JSON.parse(readFileSync(path, "utf8")) as Fixture;
  } catch {
    throw new Error("private_fixture_invalid");
  }
}

test("real bearer bootstrap provisions distinct subjects, restores IDs, and rejects stale account work", async ({
  page,
  context,
  request,
}, info) => {
  const data = fixture();
  const { actors, roles } = data.projects[info.project.name];
  const [a, b] = actors;
  const errors = observeErrors(page, () => actors.map((who) => who.accessToken!));
  await page.clock.install({ time: new Date(data.clock) });
  const auth = await provider(context, a, data.provider);
  const observations: { subject: string; user: string; ledger: string }[] = [];
  let bearerCorrect = true;
  let cookies = 0;
  let delay: ReturnType<typeof gate> | undefined;
  const fetched = gate();
  await page.route("**/api/v1/me", async (route) => {
    const bearer = route.request().headers().authorization ?? "";
    const subject = actors.find((who) => bearer === `Bearer ${who.accessToken}`)?.id;
    bearerCorrect &&= !!subject;
    if (route.request().headers().cookie) cookies += 1;
    // Pass through the actual Next rewrite, verifier, provisioning service and
    // PostgreSQL. Delay delivery only; never replace a credential or response.
    const response = await route.fetch({ maxRedirects: 0 });
    expect(response.status()).toBe(200);
    expect(response.headers()["cache-control"] === "no-store").toBe(true);
    const parsed = MeResponseSchema.safeParse(await response.json());
    expect(parsed.success).toBe(true);
    if (!parsed.success || !subject) throw new Error("real_me_contract_failed");
    observations.push({ subject, user: parsed.data.user.id, ledger: parsed.data.ledgers[0].id });
    const held = delay;
    if (held) fetched.open();
    await held?.waiting;
    await route.fulfill({ response });
  });
  try {
    await page.goto("/login");
    await login(page, a);
    await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
    expect(auth.calls.login).toBe(1);
    await page.reload();
    await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
    expect(observations.length).toBe(2);
    expect(
      observations[0].user === observations[1].user &&
        observations[0].ledger === observations[1].ledger,
    ).toBe(true);
    delay = gate();
    await page.reload();
    await fetched.waiting;
    await expect(page.getByRole("status")).toHaveText("Connecting securely…");
    await signOutFromAccount(page);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    auth.who = b;
    await login(page, b);
    delay.open();
    delay = undefined;
    await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
    expect(observations.filter((row) => row.subject === b.id).length).toBe(1);
    const first = observations[0];
    const second = observations.find((row) => row.subject === b.id)!;
    expect(first.user !== second.user && first.ledger !== second.ledger).toBe(true);
    await page.reload();
    await expect(page.getByRole("list", { name: "Ledgers" })).toBeVisible();
    const final = observations.at(-1)!;
    expect(
      final.subject === b.id && final.user === second.user && final.ledger === second.ledger,
    ).toBe(true);
    expect(bearerCorrect).toBe(true);
    expect(cookies + auth.calls.cookies + auth.calls.unexpected).toBe(0);
    expect(auth.calls.passwordCorrect).toBe(true);
    // Real authorization, independently of all displayed metadata. These
    // fixtures are committed memberships, not injected LedgerAccess values.
    for (const [ledger, minimum, token, status] of [
      [roles.shared, "viewer", roles.token, 200],
      [roles.shared, "owner", roles.token, 403],
      [roles.shared, "editor", roles.editorToken, 200],
      [roles.owned, "owner", roles.token, 200],
      [roles.foreign, "viewer", roles.token, 404],
    ] as const) {
      const response = await request.get(`/api/v1/_test/ledgers/${ledger}/${minimum}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      expect(response.status()).toBe(status);
      expect(
        response.headers()["cache-control"] === "no-store" &&
          !response.headers()["www-authenticate"],
      ).toBe(true);
    }
    const signature = roles.token.split(".");
    signature[2] = (signature[2][0] === "A" ? "B" : "A") + signature[2].slice(1);
    for (const token of [undefined, signature.join(".")]) {
      const response = await request.get("/api/v1/me", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      expect(response.status()).toBe(401);
      expect(
        response.headers()["cache-control"] === "no-store" &&
          !!response.headers()["www-authenticate"],
      ).toBe(true);
    }
    await assertPrivateValuesAbsent(page, [
      PASSWORD,
      a.accessToken!,
      b.accessToken!,
      `synthetic-refresh-${a.id}-1`,
      `synthetic-refresh-${b.id}-2`,
    ]);
    await signOutFromAccount(page);
    await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
    expect(await page.getByRole("list", { name: "Ledgers" }).count()).toBe(0);
    // "Personal" is also public product branding, not a unique private marker.
    await assertPrivateValuesAbsent(page, [
      a.displayName,
      first.user,
      first.ledger,
      second.user,
      second.ledger,
      PASSWORD,
      a.accessToken!,
      b.accessToken!,
    ]);
    expect(errors.page + errors.csp).toBe(0);
    expect(errors.sensitive).toBe(false);
  } finally {
    delay?.open();
  }
});
