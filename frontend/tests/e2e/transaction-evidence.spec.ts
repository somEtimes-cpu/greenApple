import { createHash } from "node:crypto";
import { expect, observeErrors, test } from "./auth-support";
import { enterPurchase, startCapture } from "./transaction-support";
import { syntheticJpeg, syntheticPng } from "./evidence-support";

// The same flow covers the desktop history panel and mobile standalone detail.
test("manual transaction attaches, views and detaches generated evidence", async ({
  page,
  context,
}, testInfo) => {
  const { auth, resources } = await startCapture(page, context);
  const image = syntheticPng(47, 93, 80);
  const bundleId = "00000000-0000-4000-8000-000000000201";
  const file = {
    id: "00000000-0000-4000-8000-000000000202",
    file_order: 0,
    media_type: "image/png",
    state: "processed",
  };
  const summary = {
    id: bundleId,
    title: null,
    created_at: "2026-10-18T12:00:00Z",
    status: "uploaded",
    pending_proposal_id: null,
    file_count: 1,
    first_file: file,
  };
  const controls = {
    uploaded: false,
    linked: false,
    attaches: 0,
    detaches: 0,
    bearer: true,
    cookies: 0,
  };
  const errors = observeErrors(page, () => ["synthetic-attachment.png"]);
  await context.route(
    /\/api\/v1\/ledgers\/[^/]+\/(?:evidence\/|transactions\/[^/]+\/evidence)/,
    async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const bearer = request.headers().authorization ?? "";
      controls.bearer &&= bearer.startsWith("Bearer ") && auth.issuedTokens.has(bearer.slice(7));
      if (request.headers().cookie) controls.cookies += 1;
      const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
      if (url.pathname.includes("/transactions/")) {
        if (request.method() === "GET")
          await route.fulfill({
            headers,
            json: { items: controls.linked ? [summary] : [], next_cursor: null },
          });
        else {
          expect(request.postData()).toBeNull();
          if (request.method() === "PUT") {
            controls.linked = true;
            controls.attaches += 1;
          } else {
            expect(request.method()).toBe("DELETE");
            controls.linked = false;
            controls.detaches += 1;
          }
          await route.fulfill({
            headers,
            json: {
              transaction_id: resources.records[0].id,
              evidence_bundle_id: bundleId,
              relation_type: "supports",
              created_at: summary.created_at,
            },
          });
        }
      } else if (request.method() === "POST") {
        controls.uploaded = true;
        expect(request.headers()["content-type"]).toContain("multipart/form-data; boundary=");
        await route.fulfill({
          status: 201,
          headers,
          json: {
            id: bundleId,
            status: "uploaded",
            files: [
              {
                id: file.id,
                file_order: 0,
                media_type: file.media_type,
                sha256: createHash("sha256").update(image).digest("hex"),
                byte_size_original: image.length,
              },
            ],
          },
        });
      } else if (url.pathname.includes("/files/"))
        await route.fulfill({
          headers: {
            ...headers,
            "content-type": "image/jpeg",
            "content-length": String(syntheticJpeg.length),
          },
          body: syntheticJpeg,
        });
      else if (url.pathname.endsWith(bundleId))
        await route.fulfill({
          headers,
          json: {
            ...summary,
            file_count: undefined,
            first_file: undefined,
            status: "uploaded",
            files: [file],
            next_file_order: null,
            pending_proposal_id: null,
          },
        });
      else
        await route.fulfill({
          headers,
          json: { items: controls.uploaded ? [summary] : [], next_cursor: null },
        });
    },
  );
  await enterPurchase(page, "12.3400");
  await page.getByLabel("Merchant", { exact: true }).fill("Synthetic evidence purchase");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await page
    .getByLabel("Upload files", { exact: true })
    .setInputFiles({ name: "synthetic-attachment.png", mimeType: "image/png", buffer: image });
  await expect(page.getByText("Files uploaded.", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "History", exact: true }).click();
  await page.getByRole("link", { name: "Synthetic evidence purchase", exact: true }).click();
  if (testInfo.project.name.startsWith("desktop"))
    await expect(
      page.getByRole("dialog", { name: "Transaction detail", exact: true }),
    ).toBeVisible();
  // On a phone the row opens the receipt sheet; attaching lives on the full detail.
  else await page.getByRole("link", { name: "All details", exact: true }).click();
  const section = page.getByRole("region", { name: "Receipts" });
  await section.getByRole("button", { name: "Attach a receipt", exact: true }).click();
  const picker = page.getByRole("dialog", { name: "Attach a receipt", exact: true });
  await expect(picker).toBeVisible();
  await picker.getByRole("button", { name: /Untitled receipt.*1 file/ }).click();
  await expect(picker).toHaveCount(0);
  const thumbnail = section.getByRole("button", { name: "View untitled receipt", exact: true });
  // The detail scrolls inside its panel; lazy previews load once scrolled into view.
  await thumbnail.scrollIntoViewIfNeeded();
  await expect
    .poll(async () =>
      thumbnail
        .locator("img")
        .evaluateAll(
          (nodes) => nodes.length === 1 && (nodes[0] as HTMLImageElement).naturalWidth === 2,
        ),
    )
    .toBe(true);
  await thumbnail.click();
  const viewer = page.getByRole("dialog", { name: "Receipt image", exact: true });
  await expect(viewer).toBeVisible();
  await expect
    .poll(async () =>
      viewer.getByRole("img").evaluate((node) => (node as HTMLImageElement).naturalWidth === 2),
    )
    .toBe(true);
  await page.keyboard.press("Escape");
  await expect(viewer).toHaveCount(0);
  await expect(thumbnail).toBeFocused();
  // Exercise direct routing on desktop too, after the panel path above.
  await page.goto(`/transactions/${resources.records[0].id}`);
  await expect(
    page.getByRole("button", { name: "View untitled receipt", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Detach untitled receipt", exact: true }).click();
  const confirm = page.getByRole("dialog", { name: "Detach this receipt?", exact: true });
  await confirm.getByRole("button", { name: "Detach", exact: true }).click();
  await expect(confirm).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "View untitled receipt", exact: true }),
  ).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Attach a receipt", exact: true })).toBeVisible();
  expect(resources.records[0].amount).toBe("12.3400");
  expect(controls.attaches).toBe(1);
  expect(controls.detaches).toBe(1);
  expect(controls.bearer).toBe(true);
  expect(controls.cookies).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});
