import { expect, type Page, type Response } from "@playwright/test";
import { z } from "zod";
import { MeResponseSchema } from "../../lib/me";
import { TransactionDetailSchema } from "../../features/transactions/contracts";
import { EvidenceBundleSchema } from "../../features/evidence/contracts";
import { ProposalViewSchema } from "../../features/proposals/contracts";
import { GroupDetailSchema } from "../../features/reimbursements/contracts";

export async function checked<T>(response: Response, schema: z.ZodType<T>): Promise<T> {
  if (!response.ok()) throw new Error("smoke_response_failed");
  return schema.parse(await response.json());
}

export async function login(page: Page) {
  const {
    SMOKE_BASE_URL: base,
    SMOKE_EMAIL: email,
    SMOKE_PASSWORD: password,
    SMOKE_LEDGER_ID: ledger,
  } = process.env;
  if (!base || !email || !password || !z.uuid().safeParse(ledger).success)
    throw new Error("smoke_configuration_required");
  const url = new URL(base);
  if (
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname !== "/" ||
    (url.protocol !== "https:" &&
      !(url.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)))
  )
    throw new Error("smoke_origin_invalid");
  let bearer = "";
  page.on("request", (request) => {
    const requestURL = new URL(request.url());
    if (requestURL.origin === url.origin && requestURL.pathname.startsWith("/api/v1/")) {
      const authorization = request.headers().authorization;
      if (authorization?.startsWith("Bearer ")) bearer = authorization;
    }
  });
  await page.goto("/login");
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const meResponse = page.waitForResponse(
    (response) =>
      response.url() === `${url.origin}/api/v1/me` && response.request().method() === "GET",
  );
  const [response] = await Promise.all([
    meResponse,
    page.getByRole("button", { name: "Sign in", exact: true }).click(),
  ]);
  const me = await checked(response, MeResponseSchema);
  if (
    me.ledgers.length !== 1 ||
    me.ledgers[0].id !== ledger ||
    me.ledgers[0].role !== "owner" ||
    me.ledgers[0].base_currency !== "USD"
  )
    throw new Error("smoke_ledger_required");
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  const root = `/api/v1/ledgers/${ledger}`;
  async function request<T>(path: string, method: string, schema: z.ZodType<T>, data?: unknown) {
    if (!path.startsWith(`${root}/`) || !bearer) throw new Error("smoke_scope_required");
    const response = await page.request.fetch(path, {
      method,
      headers: { Authorization: bearer },
      data,
      maxRedirects: 0,
      timeout: 30_000,
    });
    try {
      if (!response.ok()) throw new Error("smoke_request_failed");
      return schema.parse(response.status() === 204 ? undefined : await response.json());
    } finally {
      await response.dispose();
    }
  }
  return { root, request };
}
export type SmokeSession = Awaited<ReturnType<typeof login>>;

export async function createExpense(
  page: Page,
  session: SmokeSession,
  name: string,
  remember: (id: string) => void,
) {
  await page.goto("/transactions/new");
  const form = page.getByRole("form", { name: "Manual transaction", exact: true });
  await form.getByLabel("Amount", { exact: true }).fill("1.0000");
  await form.getByLabel("Merchant", { exact: true }).fill(name);
  await form.getByLabel("Category", { exact: true }).selectOption({ label: "Unclassified" });
  await form.locator("summary", { hasText: /^More$/ }).click();
  await form.getByLabel("Notes", { exact: true }).fill(name);
  const response = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === `${session.root}/transactions` &&
      response.request().method() === "POST",
  );
  const [saved] = await Promise.all([
    response
      .then((response) => checked(response, TransactionDetailSchema))
      .then((saved) => {
        remember(saved.id);
        return saved;
      }),
    form.getByRole("button", { name: "Save", exact: true }).click(),
  ]);
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
  return saved.id;
}

export async function voidExpense(session: SmokeSession, id: string) {
  const result = await session.request(
    `${session.root}/transactions/${id}/void`,
    "POST",
    TransactionDetailSchema,
  );
  expect(result.status === "voided").toBe(true);
}

export async function rejectBundle(session: SmokeSession, id: string) {
  const bundle = await session.request(
    `${session.root}/evidence/bundles/${id}`,
    "GET",
    EvidenceBundleSchema,
  );
  if (bundle.pending_proposal_id) {
    await session.request(
      `${session.root}/proposals/${bundle.pending_proposal_id}/reject`,
      "POST",
      ProposalViewSchema,
    );
  } else if (
    ["uploaded", "queued", "preprocessing", "extracting", "interpreting"].includes(bundle.status)
  ) {
    throw new Error("smoke_cleanup_processing_pending");
  }
}

export async function deleteClaim(session: SmokeSession, id: string) {
  const path = `${session.root}/reimbursements/${id}`;
  const group = await session.request(path, "GET", GroupDetailSchema);
  if (group.status !== "cancelled")
    await session.request(`${path}/status`, "POST", GroupDetailSchema, { status: "cancelled" });
  for (const expense of group.expenses) {
    await session.request(
      `${path}/expenses/${expense.transaction_id}`,
      "DELETE",
      GroupDetailSchema,
    );
  }
  await session.request(path, "DELETE", z.undefined());
}

export async function syntheticReceipt(page: Page, name: string) {
  const data = await page.evaluate((title) => {
    const canvas = document.createElement("canvas");
    canvas.width = 900;
    canvas.height = 500;
    const draw = canvas.getContext("2d")!;
    draw.fillStyle = "white";
    draw.fillRect(0, 0, 900, 500);
    draw.fillStyle = "black";
    draw.font = "28px monospace";
    [
      "SYNTHETIC TEST RECEIPT",
      title,
      new Date().toISOString().slice(0, 10),
      "Test item  USD 1.00",
      "TOTAL      USD 1.00",
      "Paid cash - not a real purchase",
    ].forEach((line, index) => draw.fillText(line, 30, 55 + index * 65));
    return canvas.toDataURL("image/png").split(",")[1];
  }, name);
  return { name: `${name}.png`, mimeType: "image/png", buffer: Buffer.from(data, "base64") };
}
