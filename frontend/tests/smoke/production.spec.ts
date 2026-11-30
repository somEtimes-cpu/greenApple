import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { EvidenceBundleSchema, EvidenceUploadSchema } from "../../features/evidence/contracts";
import { MonthlyReportSchema } from "../../features/reports/contracts";
import {
  CashFlowSchema,
  PersonalSpendingSchema,
  MerchantSpendingSchema,
} from "../../features/reports/range-contracts";
import { GroupDetailSchema } from "../../features/reimbursements/contracts";
import {
  checked,
  createExpense,
  deleteClaim,
  login,
  rejectBundle,
  syntheticReceipt,
  voidExpense,
  type SmokeSession,
} from "./support";

test.describe.configure({ mode: "serial" });
let session: SmokeSession;
test.beforeEach(async ({ page }) => {
  session = await test.step("login", () => login(page));
});

test("login", async ({ page }) => {
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
});

test("manual transaction", async ({ page }) => {
  let id: string | undefined;
  try {
    await createExpense(page, session, `greenApple-smoke-${randomUUID()}`, (value) => {
      id = value;
    });
    await page.getByRole("button", { name: "Void transaction", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Void this transaction?", exact: true })
      .getByRole("button", { name: "Void transaction", exact: true })
      .click();
    await expect(page.getByText("Voided", { exact: true }).first()).toBeVisible();
  } finally {
    if (id) await test.step("cleanup", () => voidExpense(session, id!));
  }
});

test("upload, proposal and evidence", async ({ page }) => {
  let bundleId: string | undefined;
  try {
    await test.step("upload", async () => {
      await page.goto("/evidence");
      const receipt = await syntheticReceipt(page, `greenApple-smoke-${randomUUID()}`);
      const response = page.waitForResponse(
        (response) =>
          new URL(response.url()).pathname === `${session.root}/evidence/bundles` &&
          response.request().method() === "POST",
      );
      await Promise.all([
        response
          .then((response) => checked(response, EvidenceUploadSchema))
          .then((bundle) => {
            bundleId = bundle.id;
          }),
        page.getByLabel("Upload files", { exact: true }).setInputFiles(receipt),
      ]);
    });
    await test.step("processing", async () => {
      await expect
        .poll(
          async () => {
            const bundle = await session.request(
              `${session.root}/evidence/bundles/${bundleId}`,
              "GET",
              EvidenceBundleSchema,
            );
            return bundle.pending_proposal_id !== null;
          },
          { timeout: 25 * 60_000, intervals: [2000, 5000, 10_000] },
        )
        .toBe(true);
    });
    await test.step("proposal", async () => {
      await page.goto(`/evidence?review=${bundleId}`);
      await expect(page.getByRole("form", { name: "Proposal review", exact: true })).toBeVisible();
      await page.getByRole("button", { name: "Reject", exact: true }).click();
      await page
        .getByRole("dialog", { name: "Reject proposal?", exact: true })
        .getByRole("button", { name: "Reject", exact: true })
        .click();
      await expect(page.getByText("Draft rejected.", { exact: true })).toBeVisible();
    });
    await test.step("evidence view", async () => {
      await page.getByRole("button", { name: "View files", exact: true }).click();
      await expect(page.getByRole("list", { name: "Receipt files", exact: true })).toBeVisible();
      await expect
        .poll(() =>
          page
            .getByRole("region", { name: "Untitled receipt", exact: true })
            .getByRole("img")
            .evaluateAll((images) =>
              images.some(
                (image) =>
                  image instanceof HTMLImageElement &&
                  image.src.startsWith("blob:") &&
                  image.complete &&
                  image.naturalWidth > 0,
              ),
            ),
        )
        .toBe(true);
    });
  } finally {
    if (bundleId) await test.step("cleanup", () => rejectBundle(session, bundleId!));
  }
});

test("reimbursement", async ({ page }) => {
  let expenseId: string | undefined;
  let claimId: string | undefined;
  const name = `greenApple-smoke-${randomUUID()}`;
  try {
    await createExpense(page, session, name, (id) => {
      expenseId = id;
    });
    await page.goto("/reimbursements");
    await page
      .locator(".page-title")
      .getByRole("button", { name: "New claim", exact: true })
      .click();
    const editor = page.getByRole("dialog", { name: "New claim", exact: true });
    await editor.getByRole("textbox", { name: "Name", exact: true }).fill(name);
    const response = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `${session.root}/reimbursements` &&
        response.request().method() === "POST",
    );
    await Promise.all([
      response
        .then((response) => checked(response, GroupDetailSchema))
        .then((claim) => {
          claimId = claim.id;
        }),
      editor.getByRole("button", { name: "Create claim", exact: true }).click(),
    ]);
    await page.getByRole("button", { name: "Add expenses", exact: true }).click();
    const picker = page.getByRole("dialog", { name: "Add expenses", exact: true });
    await picker.getByLabel("Merchant", { exact: true }).fill(name);
    await picker.getByRole("button", { name: new RegExp(name) }).click();
    await picker.getByRole("textbox", { name: "Reimbursable amount", exact: true }).fill("1.0000");
    await picker.getByRole("button", { name: "Add to claim", exact: true }).click();
    await expect(picker).not.toBeVisible();
    await expect(page.getByRole("button", { name: "Remove expense", exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Cancel claim", exact: true }).click();
    await page
      .getByRole("dialog", { name: "Cancel claim", exact: true })
      .getByRole("button", { name: "Cancel claim", exact: true })
      .click();
    await expect(page.getByText("Cancelled", { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "Remove expense", exact: true }).click();
    await page.getByRole("button", { name: "Delete empty claim", exact: true }).click();
    const deletion = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `${session.root}/reimbursements/${claimId}` &&
        response.request().method() === "DELETE",
    );
    await page
      .getByRole("dialog", { name: "Delete empty claim", exact: true })
      .getByRole("button", { name: "Delete empty claim", exact: true })
      .click();
    expect((await deletion).status() === 204).toBe(true);
    claimId = undefined;
  } finally {
    await test.step("cleanup", async () => {
      try {
        if (claimId) await deleteClaim(session, claimId);
      } finally {
        if (expenseId) await voidExpense(session, expenseId);
      }
    });
  }
});

test("reports", async ({ page }) => {
  await test.step("cash flow", async () => {
    const monthly = page.waitForResponse(
      (response) => new URL(response.url()).pathname === `${session.root}/reports/monthly`,
    );
    const cash = page.waitForResponse(
      (response) => new URL(response.url()).pathname === `${session.root}/reports/cash-flow`,
    );
    await Promise.all([
      monthly.then((response) => checked(response, MonthlyReportSchema)),
      cash.then((response) => checked(response, CashFlowSchema)),
      page.goto("/reports"),
    ]);
    await expect(page.locator(".report-status")).toContainText(
      /Report ready|No contributing transactions/,
    );
    await expect(
      page.getByRole("heading", { name: "Monthly cash flow", exact: true }),
    ).toBeVisible();
  });
  await test.step("personal spending", async () => {
    const spending = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `${session.root}/reports/personal-spending`,
    );
    const merchants = page.waitForResponse(
      (response) => new URL(response.url()).pathname === `${session.root}/reports/merchants`,
    );
    await Promise.all([
      spending.then((response) => checked(response, PersonalSpendingSchema)),
      merchants.then((response) => checked(response, MerchantSpendingSchema)),
      page.getByRole("radio", { name: "Personal spending", exact: true }).check(),
    ]);
    await expect(page.getByText("Loading report…", { exact: true })).not.toBeVisible();
    await expect(page.locator(".report-analysis").getByRole("alert")).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: "Personal spending", exact: true }),
    ).toBeVisible();
  });
});
