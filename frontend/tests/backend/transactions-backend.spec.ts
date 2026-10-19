import { readFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import type { APIRequestContext, BrowserContext, Page, TestInfo } from "@playwright/test";
import {
  signOutFromAccount,
  assertPrivateValuesAbsent,
  expect,
  gate,
  login,
  observeErrors,
  provider,
  test,
  type Actor,
} from "../e2e/auth-support";
import {
  closeDetailPanel,
  moreDetails,
  financialValuesAbsentFromPersistence,
} from "../e2e/transaction-support";

type Project = {
  actors: Actor[];
  categories: Record<string, Record<string, string>>;
  methods: Record<string, string>;
  records: Record<string, string>;
  shared: string;
};
type Fixture = {
  provider: string;
  clock: number;
  control: string;
  projects: Record<string, Project>;
};
function fixture(info: TestInfo) {
  let value: Fixture | undefined;
  try {
    value = JSON.parse(readFileSync(process.env.PEI_BROWSER_FIXTURE_PATH!, "utf8")) as Fixture;
  } catch {
    /* Fixed boundary below. */
  }
  if (!value?.projects[info.project.name]) throw new Error("private_financial_fixture_unavailable");
  return { data: value, project: value.projects[info.project.name] };
}
async function control(request: APIRequestContext, data: Fixture, info: TestInfo, action: string) {
  const response = await request.post(`/api/v1/_financial/${info.project.name}/${action}`, {
    headers: { "x-financial-control": data.control },
  });
  expect(response.status() === 200).toBe(true);
  return (await response.json()) as Record<string, unknown>;
}
async function open(
  page: Page,
  context: BrowserContext,
  data: Fixture,
  project: Project,
  route = "/transactions/new",
  who = project.actors[0],
  ledgerName = who.ledgerName,
) {
  await page.clock.install({ time: new Date(data.clock) });
  const auth = await provider(context, who, data.provider);
  await page.goto("/login");
  await login(page, who);
  await expect(page).toHaveURL("/");
  await page.goto(route);
  await page.getByRole("button", { name: `Open ledger: ${ledgerName}`, exact: true }).click();
  return auth;
}
async function purchase(
  page: Page,
  project: Project,
  amount = "0.3000",
  category = project.categories.a.ordinary,
) {
  await page.getByLabel("Amount", { exact: true }).fill(amount);
  await page.getByLabel("Category", { exact: true }).selectOption(category);
}
async function save(page: Page) {
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
}
function path(ledger: string, id?: string) {
  return `/api/v1/ledgers/${ledger}/transactions${id ? `/${id}` : ""}`;
}
function payload(category: string, overrides: Record<string, unknown> = {}) {
  return {
    direction: "outflow",
    transaction_kind: "purchase",
    amount: "1.0000",
    currency: "USD",
    occurred_on: "2026-10-08",
    allocations: [{ category_id: category, amount: "1.0000" }],
    ...overrides,
  };
}
async function api(
  request: APIRequestContext,
  who: Actor,
  method: string,
  url: string,
  body?: unknown,
) {
  const response = await request.fetch(url, {
    method,
    headers: { Authorization: `Bearer ${who.accessToken}` },
    ...(body === undefined ? {} : { data: body }),
    maxRedirects: 0,
  });
  expect(response.headers()["cache-control"] === "no-store").toBe(true);
  return response;
}
async function denied(
  request: APIRequestContext,
  data: Fixture,
  info: TestInfo,
  who: Actor,
  method: string,
  url: string,
  status: number,
  body?: unknown,
) {
  await control(request, data, info, "snapshot");
  const response = await api(request, who, method, url, body);
  expect(response.status() === status).toBe(true);
  expect((await control(request, data, info, "unchanged")).unchanged).toBe(true);
  return response;
}
async function historyReady(page: Page, appended = false) {
  await expect(page.locator(".history-days")).toBeVisible();
  await expect(page.locator(".history-result-status")).toHaveCount(0);
  if (appended)
    await expect.poll(() => page.locator(".history-day li").count()).toBeGreaterThan(50);
}

test("real purchase, minimal and split PATCH, provenance and deliberate void persist with audit", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project } = fixture(info);
  const errors = observeErrors(page, () => project.actors.map((a) => a.accessToken!));
  const seen = new Set<string>();
  const cursors: string[] = [];
  let noStore = true;
  let metadataOnly = false;
  let bodylessVoid = false;
  await page.route(/\/api\/v1\/ledgers\//, async (route) => {
    const req = route.request();
    const response = await route.fetch({ maxRedirects: 0 });
    noStore &&= response.headers()["cache-control"] === "no-store" && !req.headers().cookie;
    const path = new URL(req.url()).pathname;
    if (req.method() === "GET" && path.endsWith("/transactions")) {
      const body = await response.json();
      if (body.next_cursor) cursors.push(body.next_cursor);
    }
    seen.add(
      path.endsWith("categories")
        ? "categories"
        : path.endsWith("payment-methods")
          ? "methods"
          : req.method() === "PATCH"
            ? "patch"
            : path.endsWith("/void")
              ? "void"
              : req.method() === "POST"
                ? "create"
                : /\/transactions\/[^/]+$/.test(path)
                  ? "detail"
                  : "history",
    );
    if (req.method() === "PATCH")
      metadataOnly ||= JSON.stringify(Object.keys(req.postDataJSON()).sort()) === '["notes"]';
    if (path.endsWith("/void")) bodylessVoid = req.postData() === null;
    await route.fulfill({ response });
  });
  await open(page, context, data, project);
  await purchase(page, project);
  await save(page);
  expect((await control(request, data, info, "annotate")).annotated).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Reviewed note");
  await save(page);
  expect((await control(request, data, info, "provenance")).preserved).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByRole("button", { name: "Split", exact: true }).click();
  await page.getByLabel("Allocation amount 1", { exact: true }).fill("0.1000");
  await page.getByRole("button", { name: "Assign remainder to Unclassified", exact: true }).click();
  await save(page);
  await control(request, data, info, "annotate");
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByLabel("Amount", { exact: true }).fill("0.4000");
  await page.getByRole("button", { name: "Assign remainder to Unclassified", exact: true }).click();
  await save(page);
  expect((await control(request, data, info, "retained-pair")).preserved).toBe(true);
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: "Cancel", exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Void transaction", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await dialog.getByRole("button", { name: "Void transaction", exact: true }).click();
  await expect(
    page.locator(".transaction-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  expect((await control(request, data, info, "journey")).valid).toBe(true);
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await historyReady(page);
  await expect(page.locator(".history-day li")).toHaveCount(50);
  await page.getByRole("button", { name: "Load more", exact: true }).click();
  await historyReady(page, true);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await historyReady(page);
  await expect(page.locator(".history-day li")).toHaveCount(50);
  expect(
    noStore &&
      metadataOnly &&
      bodylessVoid &&
      ["categories", "methods", "create", "history", "detail", "patch", "void"].every((value) =>
        seen.has(value),
      ),
  ).toBe(true);
  expect(errors.page + errors.csp === 0 && !errors.sensitive && cursors.length > 0).toBe(true);
  await financialValuesAbsentFromPersistence(page, ["Reviewed note", ...cursors]);
});

test("exact maximum, zero kinds, methods, null clearing and UTC microseconds traverse real persistence", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project } = fixture(info);
  await open(page, context, data, project);
  await purchase(page, project, "999999999999999.9999");
  await moreDetails(page);
  await page.getByLabel("Payment method", { exact: true }).selectOption(project.methods.card);
  await page.getByLabel("Exact time", { exact: true }).fill("2026-10-08T12:30:00.123456-05:00");
  await page.getByLabel("Notes", { exact: true }).fill("Edge maximum");
  await save(page);
  const id = new URL(page.url()).pathname.split("/").at(-1)!;
  const saved = await (
    await api(request, project.actors[0], "GET", path(project.actors[0].ledgerId, id))
  ).json();
  expect(
    saved.amount === "999999999999999.9999" &&
      saved.allocations[0].amount === saved.amount &&
      saved.occurred_at === "2026-10-08T17:30:00.123456Z" &&
      saved.payment_method_id === project.methods.card,
  ).toBe(true);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await moreDetails(page);
  await page.getByLabel("Exact time", { exact: true }).fill("");
  await page.getByLabel("Notes", { exact: true }).fill("");
  await page.getByLabel("Payment method", { exact: true }).selectOption("");
  await save(page);
  const cleared = await (
    await api(request, project.actors[0], "GET", path(project.actors[0].ledgerId, id))
  ).json();
  expect(
    cleared.notes === null && cleared.occurred_at === null && cleared.payment_method_id === null,
  ).toBe(true);
  for (const [kind, direction] of [
    ["purchase", "outflow"],
    ["income", "inflow"],
    ["refund", "inflow"],
    ["reimbursement", "inflow"],
    ["transfer", "outflow"],
    ["adjustment", "outflow"],
  ]) {
    await page.getByRole("link", { name: "New transaction", exact: true }).click();
    await page.getByLabel(direction === "outflow" ? "Out" : "In", { exact: true }).check();
    await moreDetails(page);
    await page.getByLabel("Kind", { exact: true }).selectOption(kind);
    await page.getByLabel("Amount", { exact: true }).fill("0");
    if (kind === "purchase")
      await page.getByLabel("Payment method", { exact: true }).selectOption(project.methods.cash);
    await save(page);
    const key = new URL(page.url()).pathname.split("/").at(-1)!;
    const row = await (
      await api(request, project.actors[0], "GET", path(project.actors[0].ledgerId, key))
    ).json();
    expect(
      row.amount === "0.0000" &&
        row.allocations.length === 0 &&
        row.transaction_kind === kind &&
        row.direction === direction,
    ).toBe(true);
  }
  expect((await control(request, data, info, "edges")).valid).toBe(true);
});

test("fresh JWT membership and reference authority deny without any financial changes", async ({
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  const [a, b] = p.actors;
  const missing = randomUUID();
  const ordinary = p.categories.a.ordinary;
  for (const foreign of [b.ledgerId, missing]) {
    for (const [method, suffix, body] of [
      ["GET", "", undefined],
      ["GET", `/${p.records.foreign}`, undefined],
      ["POST", "", payload(ordinary)],
      ["PATCH", `/${p.records.foreign}`, { notes: "Denied" }],
      ["POST", `/${p.records.foreign}/void`, undefined],
    ] as const)
      await denied(request, data, info, a, method, path(foreign) + suffix, 404, body);
    for (const resource of ["categories", "payment-methods"])
      await denied(request, data, info, a, "GET", `/api/v1/ledgers/${foreign}/${resource}`, 404);
  }
  for (const id of [p.records.foreign, missing])
    for (const [method, suffix, body] of [
      ["GET", "", undefined],
      ["PATCH", "", { notes: "Denied" }],
      ["POST", "/void", undefined],
    ] as const)
      await denied(request, data, info, a, method, path(a.ledgerId, id) + suffix, 404, body);
  for (const category of [p.categories.b.ordinary, missing])
    await denied(request, data, info, a, "POST", path(a.ledgerId), 404, payload(category));
  for (const method of [p.methods.shared, missing])
    await denied(
      request,
      data,
      info,
      a,
      "POST",
      path(a.ledgerId),
      404,
      payload(ordinary, { payment_method_id: method }),
    );
  for (const body of [
    payload(p.categories.a.inflow),
    payload(p.categories.a.historical),
    payload(ordinary, { payment_method_id: p.methods.historical }),
    payload(ordinary, { amount: "1.00001" }),
    payload(ordinary, { allocations: [{ category_id: ordinary, amount: "0.9999" }] }),
    payload(ordinary, {
      allocations: [
        { category_id: ordinary, amount: "0.5000" },
        { category_id: ordinary, amount: "0.5000" },
      ],
    }),
  ])
    await denied(request, data, info, a, "POST", path(a.ledgerId), 422, body);
  await denied(request, data, info, b, "POST", path(p.shared), 403, { amount: "malformed" });
  const shared = await api(
    request,
    a,
    "POST",
    path(p.shared),
    payload(p.categories.shared.ordinary),
  );
  expect(shared.status() === 201).toBe(true);
  const sharedId = (await shared.json()).id;
  await denied(request, data, info, b, "PATCH", path(p.shared, sharedId), 403, { notes: "Denied" });
  await denied(request, data, info, b, "POST", path(p.shared, sharedId) + "/void", 403);
  await control(request, data, info, "downgrade");
  await denied(
    request,
    data,
    info,
    a,
    "POST",
    path(p.shared),
    403,
    payload(p.categories.shared.ordinary),
  );
  await control(request, data, info, "restore");
  expect(
    (
      await api(request, a, "PATCH", path(p.shared, sharedId), { notes: "Editor allowed" })
    ).status() === 200,
  ).toBe(true);
  const signature = a.accessToken!.split(".");
  signature[2] = (signature[2][0] === "A" ? "B" : "A") + signature[2].slice(1);
  const invalid = await denied(
    request,
    data,
    info,
    { ...a, accessToken: signature.join(".") },
    "POST",
    path(a.ledgerId),
    401,
    payload(ordinary),
  );
  expect(!!invalid.headers()["www-authenticate"]).toBe(true);
});

test("inactive pairs, deficient history and more than one hundred allocations remain honest and editable", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  const a = p.actors[0];
  await open(page, context, data, p, `/transactions/${p.records.inactive}`);
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Historical metadata");
  await save(page);
  expect(
    (
      await api(request, a, "PATCH", path(a.ledgerId, p.records.inactive), {
        allocations: [{ category_id: p.categories.a.historical, amount: "1.0000" }],
      })
    ).status() === 200,
  ).toBe(true);
  await denied(request, data, info, a, "PATCH", path(a.ledgerId, p.records.inactive), 422, {
    amount: "2.0000",
    allocations: [{ category_id: p.categories.a.historical, amount: "2.0000" }],
  });
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await historyReady(page);
  await page
    .locator(`.history-day .ui-list-leading a[href='/transactions/${p.records.many}']`)
    .click();
  await expect(
    page.getByRole("list").filter({ hasText: "Legacy category 000" }).getByRole("listitem"),
  ).toHaveCount(101);
  let minimalLegacyPatch = false;
  await page.route(`**${path(a.ledgerId, p.records.many)}`, async (route) => {
    if (route.request().method() === "PATCH")
      minimalLegacyPatch =
        JSON.stringify(route.request().postDataJSON()) ===
        '{"merchant_display_name":"Legacy metadata"}';
    await route.continue();
  });
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByLabel("Merchant", { exact: true }).fill("Legacy metadata");
  await save(page);
  const legacy = await (await api(request, a, "GET", path(a.ledgerId, p.records.many))).json();
  expect(
    legacy.allocations.length === 101 &&
      legacy.notes === "legacy-note-".repeat(7000) &&
      minimalLegacyPatch,
  ).toBe(true);
  expect((await control(request, data, info, "legacy-provenance")).preserved).toBe(true);
  await page.getByRole("link", { name: "Back to history", exact: true }).click();
  await historyReady(page);
  await page
    .locator(`.history-day .ui-list-leading a[href='/transactions/${p.records.deficient}']`)
    .click();
  await expect(page.getByText("No recorded allocations.", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByRole("button", { name: "Use Unclassified", exact: true }).click();
  await save(page);
  const repaired = await (
    await api(request, a, "GET", path(a.ledgerId, p.records.deficient))
  ).json();
  expect(
    repaired.allocations.length === 1 &&
      repaired.allocations[0].category_id === p.categories.a.fallback &&
      repaired.allocations[0].amount === "2.0000",
  ).toBe(true);
  await page.getByRole("button", { name: "Void transaction", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Void this transaction?", exact: true })
    .getByRole("button", { name: "Void transaction", exact: true })
    .click();
  await expect(
    page.locator(".transaction-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  await signOutFromAccount(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await context.unroute(`${data.provider}/**`);
  await provider(context, p.actors[1], data.provider);
  await login(page, p.actors[1]);
  await expect(page).toHaveURL("/");
  await page.goto("/transactions/new");
  await page
    .getByRole("button", { name: `Open ledger: ${p.actors[1].ledgerName}`, exact: true })
    .click();
  await moreDetails(page);
  await expect(
    page.getByText("No saved payment methods. You can save without one.", { exact: true }),
  ).toBeVisible();
  await purchase(page, p, "1.0000", p.categories.b.ordinary);
  await save(page);
});

test("actual viewer presentation is read-only and server HTML and RSC contain no private financial content", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  await open(page, context, data, p, "/transactions", p.actors[1], "Team ledger");
  await historyReady(page);
  expect(
    (await page.getByRole("link", { name: "New transaction", exact: true }).count()) === 0,
  ).toBe(true);
  const item = page.locator(".history-day .ui-list-leading a").first();
  await item.click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(
    (await page.getByRole("link", { name: "Edit transaction", exact: true }).count()) === 0 &&
      (await page.getByRole("button", { name: "Void transaction", exact: true }).count()) === 0,
  ).toBe(true);
  for (const url of [
    "/transactions",
    "/transactions/new",
    `/transactions/${p.records.inactive}`,
    `/transactions/${p.records.inactive}/edit`,
  ]) {
    for (const headers of [{}, { RSC: "1" }] as Record<string, string>[]) {
      const response = await request.get(url, { headers });
      const body = await response.text();
      expect(
        response.status() === 200 &&
          ["Historical metadata", "Reviewed note", "Team ledger", p.actors[0].accessToken!].every(
            (value) => !body.includes(value),
          ),
      ).toBe(true);
    }
  }
});

test("an acknowledged create with a lost response remains uncertain through inspection until deliberate resend", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  const baseline = (await control(request, data, info, "observe")).created as number;
  let posts = 0;
  let candidate = "";
  await page.route(/\/transactions$/, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    posts += 1;
    const actual = await route.fetch({ maxRedirects: 0 });
    expect(actual.status() === 201).toBe(true);
    candidate = (await actual.json()).id;
    expect((await control(request, data, info, "observe")).created).toBe(baseline + posts);
    if (posts === 1) await route.abort("failed");
    else await route.fulfill({ response: actual });
  });
  await open(page, context, data, p);
  await purchase(page, p, "2.0001");
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Uncertain private note");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/Saving may have succeeded/)).toBeVisible();
  await page.getByRole("link", { name: "View history", exact: true }).click();
  await historyReady(page);
  await page.getByRole("button", { name: "Load more", exact: true }).click();
  await historyReady(page, true);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await historyReady(page);
  await expect(page.locator(".history-day li")).toHaveCount(50);
  await page.locator(`.history-day .ui-list-leading a[href='/transactions/${candidate}']`).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await closeDetailPanel(page);
  await page.getByRole("link", { name: "Resume draft", exact: true }).click();
  await moreDetails(page);
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("2.0001");
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue("Uncertain private note");
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  expect(posts === 1).toBe(true);
  await financialValuesAbsentFromPersistence(page, ["Uncertain private note", "cursor="]);
  await page.getByRole("button", { name: "Save as another transaction", exact: true }).click();
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Cancel", exact: true }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  expect(posts === 1).toBe(true);
  const first = candidate;
  await page.getByRole("button", { name: "Save as another transaction", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Save as another transaction", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  expect(posts === 2 && first !== candidate).toBe(true);
  expect((await control(request, data, info, "observe")).created).toBe(baseline + 2);
});

for (const outcome of ["navigation-success", "account-success", "account-error"])
  test(`late real create delivery cannot take over a newer view (${outcome})`, async ({
    page,
    context,
    request,
  }, info) => {
    const { data, project: p } = fixture(info);
    const pending = gate(),
      fetched = gate(),
      delivered = gate();
    let posts = 0;
    const baseline = (await control(request, data, info, "observe")).created as number;
    await page.route(/\/transactions$/, async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      posts += 1;
      const actual = await route.fetch({ maxRedirects: 0 });
      expect(actual.status() === 201).toBe(true);
      expect((await control(request, data, info, "observe")).created).toBe(baseline + 1);
      fetched.open();
      try {
        await pending.waiting;
        if (outcome === "account-error") await route.abort("failed");
        else await route.fulfill({ response: actual });
      } finally {
        delivered.open();
      }
    });
    const auth = await open(page, context, data, p);
    await purchase(page, p);
    await moreDetails(page);
    await page.getByLabel("Notes", { exact: true }).fill("Late old account note");
    try {
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await fetched.waiting;
      if (outcome === "navigation-success") {
        await page
          .locator(".transaction-breadcrumb")
          .getByRole("link", { name: "History", exact: true })
          .click();
        await historyReady(page);
        pending.open();
        await delivered.waiting;
        await expect(page.getByRole("link", { name: "Resume draft", exact: true })).toHaveCount(0);
        await expect(page).toHaveURL("/transactions");
      } else {
        await signOutFromAccount(page);
        await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
        await assertPrivateValuesAbsent(page, ["Late old account note", p.actors[0].ledgerName]);
        auth.who = p.actors[1];
        await login(page, p.actors[1]);
        await expect(page).toHaveURL("/");
        await page
          .getByRole("button", { name: `Open ledger: ${p.actors[1].ledgerName}`, exact: true })
          .click();
        await historyReady(page);
        pending.open();
        await delivered.waiting;
        await assertPrivateValuesAbsent(page, ["Late old account note", p.actors[0].ledgerName]);
        await expect(page.getByRole("link", { name: "Resume draft", exact: true })).toHaveCount(0);
      }
      expect(posts === 1 && auth.calls.refresh === 0).toBe(true);
    } finally {
      pending.open();
    }
  });

test("stale actual history cannot replace a newer page or its retained draft", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  const a = p.actors[0];
  const older = await api(
    request,
    a,
    "POST",
    path(a.ledgerId),
    payload(p.categories.a.ordinary, {
      occurred_on: "2098-01-01",
      merchant_display_name: "Earlier page marker",
    }),
  );
  expect(older.status() === 201).toBe(true);
  await open(page, context, data, p);
  await purchase(page, p);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Retained stale read draft");
  const pending = gate(),
    fetched = gate(),
    delivered = gate();
  let hold = true;
  let queriesSafe = true;
  await page.route(/\/api\/v1\/ledgers\/[0-9a-f-]+\/transactions\?/, async (route) => {
    const url = new URL(route.request().url());
    queriesSafe &&=
      url.searchParams.get("status") === "all" &&
      url.searchParams.get("limit") === "50" &&
      [...url.searchParams.keys()].every((k) => ["status", "limit", "cursor"].includes(k));
    const actual = await route.fetch({ maxRedirects: 0 });
    if (hold) {
      hold = false;
      fetched.open();
      try {
        await pending.waiting;
        await route.fulfill({ response: actual });
      } finally {
        delivered.open();
      }
    } else await route.fulfill({ response: actual });
  });
  try {
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await fetched.waiting;
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    const fresh = await api(
      request,
      a,
      "POST",
      path(a.ledgerId),
      payload(p.categories.a.ordinary, {
        occurred_on: "2099-01-01",
        merchant_display_name: "Latest page marker",
      }),
    );
    expect(fresh.status() === 201).toBe(true);
    const freshId = (await fresh.json()).id;
    await page
      .locator(".transaction-breadcrumb")
      .getByRole("link", { name: "History", exact: true })
      .click();
    await historyReady(page);
    const first = page.locator(".history-day .ui-list-leading a").first();
    await expect(first).toHaveAttribute("href", `/transactions/${freshId}`);
    pending.open();
    await delivered.waiting;
    await expect(first).toHaveAttribute("href", `/transactions/${freshId}`);
    await page.getByRole("link", { name: "Resume draft", exact: true }).click();
    await moreDetails(page);
    await expect(page.getByLabel("Notes", { exact: true })).toHaveValue(
      "Retained stale read draft",
    );
    expect(queriesSafe).toBe(true);
    await financialValuesAbsentFromPersistence(page, ["Retained stale read draft", "cursor="]);
  } finally {
    pending.open();
  }
});

test("a concurrent real void rejects stale financial PATCH without deleting allocations", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  await open(page, context, data, p);
  await purchase(page, p);
  await save(page);
  const id = new URL(page.url()).pathname.split("/").at(-1)!;
  await page.getByRole("link", { name: "Edit transaction", exact: true }).click();
  await page.getByLabel("Amount", { exact: true }).fill("0.5000");
  expect(
    (await api(request, p.actors[0], "POST", path(p.actors[0].ledgerId, id) + "/void")).status() ===
      200,
  ).toBe(true);
  await control(request, data, info, "snapshot");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(
    page.getByText("This transaction is voided. Load its current read-only detail.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("0.50");
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  expect((await control(request, data, info, "unchanged")).unchanged).toBe(true);
  await page.getByRole("link", { name: "View current read-only detail", exact: true }).click();
  await expect(
    page.locator(".transaction-detail").getByText("Voided", { exact: true }),
  ).toBeVisible();
  const actual = await (
    await api(request, p.actors[0], "GET", path(p.actors[0].ledgerId, id))
  ).json();
  expect(
    actual.amount === "0.3000" &&
      actual.allocations.length === 1 &&
      actual.allocations[0].amount === "0.3000",
  ).toBe(true);
});

test("tampered displayed role cannot override the actual viewer or revoked membership", async ({
  page,
  context,
  request,
}, info) => {
  const { data, project: p } = fixture(info);
  const viewer = p.actors[1];
  await page.route("**/api/v1/me", async (route) => {
    const actual = await route.fetch({ maxRedirects: 0 });
    const body = await actual.json();
    for (const ledger of body.ledgers) if (ledger.id === p.shared) ledger.role = "owner";
    await route.fulfill({ response: actual, json: body });
  });
  await open(page, context, data, p, "/transactions/new", viewer, "Team ledger");
  await purchase(page, p, "1.0000", p.categories.shared.ordinary);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Disabled viewer draft");
  await control(request, data, info, "snapshot");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(
    page.getByText(
      "This ledger is read-only. Your same-ledger draft is kept for review or deliberate discard.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  expect((await control(request, data, info, "unchanged")).unchanged).toBe(true);
  await expect(page.getByLabel("Notes", { exact: true })).toHaveValue("Disabled viewer draft");
  await signOutFromAccount(page);
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeEnabled();
  await context.unroute(`${data.provider}/**`);
  await provider(context, p.actors[0], data.provider);
  await login(page, p.actors[0]);
  await expect(page).toHaveURL("/");
  await page.goto("/transactions/new");
  await page.getByRole("button", { name: "Open ledger: Team ledger", exact: true }).click();
  await purchase(page, p, "1.0000", p.categories.shared.ordinary);
  await moreDetails(page);
  await page.getByLabel("Notes", { exact: true }).fill("Revoked private draft");
  await control(request, data, info, "revoke");
  await control(request, data, info, "snapshot");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(
    page.getByText("This transaction or a selected reference is unavailable, or access changed.", {
      exact: true,
    }),
  ).toBeVisible();
  expect((await control(request, data, info, "unchanged")).unchanged).toBe(true);
  await page
    .locator(".transaction-breadcrumb")
    .getByRole("link", { name: "History", exact: true })
    .click();
  await expect(page.getByText(/Protected results are hidden/)).toBeVisible();
  await assertPrivateValuesAbsent(page, ["Revoked private draft", "Team ledger"]);
  await denied(request, data, info, p.actors[0], "GET", path(p.shared), 404);
});
