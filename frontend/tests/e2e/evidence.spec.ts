import { createHash } from "node:crypto";
import { syntheticJpeg, syntheticPng } from "./evidence-support";
import { expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { financialResources } from "./transaction-support";

test("429 upload explains the pause and does not replay", async ({ page, context }) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  let uploads = 0;
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    if (route.request().method() === "POST") {
      uploads++;
      return route.fulfill({
        status: 429,
        headers: { "retry-after": "3600", "cache-control": "no-store" },
        json: { error: { code: "rate_limited", message: "Try later.", details: {} } },
      });
    }
    return route.fulfill({
      json: route.request().url().includes("review-count")
        ? { count: 0 }
        : route.request().url().includes("/counts")
          ? { all: 0, review: 0, processing: 0, failed: 0, saved: 0 }
          : { items: [], next_cursor: null },
    });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await page
    .getByRole("navigation", { name: "Transactions" })
    .filter({ visible: true })
    .getByRole("link", { name: "Receipts", exact: true })
    .click();
  await page.getByLabel("Upload files", { exact: true }).setInputFiles({
    name: "synthetic.png",
    mimeType: "image/png",
    buffer: syntheticPng(47, 93, 80),
  });
  await expect(page.getByText(/Upload limit reached/)).toBeVisible();
  await expect(
    page.getByText("No receipts yet. Take a photo or upload a file to start.", { exact: true }),
  ).toBeVisible();
  expect(uploads).toBe(1);
});

test("failed evidence retries processing and reaches a processed preview", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const bundleId = "00000000-0000-4000-8000-000000000201";
  const file = {
    id: "00000000-0000-4000-8000-000000000202",
    file_order: 0,
    media_type: "image/png",
  };
  const metadata = { id: bundleId, title: "Retry evidence", created_at: "2026-10-18T12:00:00Z" };
  let retries = 0;
  let reads = 0;
  const errors = observeErrors(page);
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    expect(auth.issuedTokens.has((request.headers().authorization ?? "").slice(7))).toBe(true);
    expect(request.headers().cookie).toBeUndefined();
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: 1, review: 0, processing: retries ? 1 : 0, failed: retries ? 0 : 1, saved: 0 },
      });
    if (url.pathname.endsWith("/process")) {
      expect(request.method()).toBe("POST");
      retries += 1;
      await route.fulfill({ status: 202, headers, json: { id: bundleId, status: "queued" } });
    } else if (url.pathname.includes("/files/")) {
      await route.fulfill({
        headers: { ...headers, "content-type": "image/jpeg" },
        body: syntheticJpeg,
      });
    } else if (url.pathname.endsWith(bundleId)) {
      if (retries) reads += 1;
      const state = !retries ? "failed" : reads >= 2 ? "processed" : "not_processed";
      await route.fulfill({
        headers,
        json: {
          ...metadata,
          status: !retries ? "failed" : state === "processed" ? "uploaded" : "preprocessing",
          files: [{ ...file, state }],
          next_file_order: null,
          pending_proposal_id: null,
        },
      });
    } else {
      await route.fulfill({
        headers,
        json: {
          items: [
            {
              ...metadata,
              status: "failed",
              pending_proposal_id: null,
              file_count: 1,
              first_file: { ...file, state: "failed" },
            },
          ],
          next_cursor: null,
        },
      });
    }
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await page.getByRole("button", { name: "Open Retry evidence", exact: true }).click();
  await expect(page.getByRole("link", { name: "Enter it manually", exact: true })).toHaveAttribute(
    "href",
    "/transactions/new",
  );
  const retry = page.getByRole("button", { name: "Try again", exact: true });
  await retry.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Processing…", { exact: true })).toBeVisible();
  const preview = page.getByRole("button", { name: "Open file 1", exact: true }).locator("img");
  await expect
    .poll(async () =>
      preview.evaluateAll(
        (images) => images.length === 1 && (images[0] as HTMLImageElement).naturalWidth === 2,
      ),
    )
    .toBe(true);
  await expect(retry).toHaveCount(0);
  expect(retries).toBe(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("three synthetic images reorder persistently with responsive keyboard viewing", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const images = [syntheticPng(47, 93, 80), syntheticPng(154, 107, 18), syntheticPng(179, 65, 46)];
  const bundleId = "00000000-0000-4000-8000-000000000101";
  const files = images.map((_, index) => ({
    id: `00000000-0000-4000-8000-00000000011${index}`,
    file_order: index,
    media_type: "image/png",
    state: "processed",
  }));
  let bundleReads = 0;
  let orderedFiles = [...files];
  const metadata = { id: bundleId, title: null, created_at: "2026-10-18T12:00:00Z" };
  const controls = {
    uploaded: false,
    uploads: 0,
    reorders: 0,
    downloads: 0,
    archival: [] as string[],
    bearer: true,
    cookies: 0,
    multipart: true,
  };
  const errors = observeErrors(page, () => [
    "synthetic-front.png",
    "synthetic-back.png",
    "synthetic-third.png",
  ]);
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const bearer = request.headers().authorization ?? "";
    controls.bearer &&= bearer.startsWith("Bearer ") && auth.issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: controls.uploaded ? 1 : 0, review: 0, processing: 0, failed: 0, saved: 0 },
      });
    if (request.method() === "PUT" && url.pathname.endsWith("/order")) {
      const ids = request.postDataJSON().file_ids as string[];
      expect(ids).toEqual([files[0].id, files[2].id, files[1].id]);
      controls.reorders += 1;
      orderedFiles = ids.map((id, file_order) => ({
        ...files.find((file) => file.id === id)!,
        file_order,
      }));
      await route.fulfill({
        headers,
        json: {
          ...metadata,
          status: "uploaded",
          files: orderedFiles,
          next_file_order: null,
          pending_proposal_id: null,
        },
      });
    } else if (request.method() === "POST") {
      controls.uploads += 1;
      controls.uploaded = true;
      controls.multipart &&=
        request.headers()["content-type"].startsWith("multipart/form-data; boundary=") &&
        request
          .postDataBuffer()
          ?.toString("latin1")
          .match(/name="files"/g)?.length === 3;
      await route.fulfill({
        status: 201,
        headers,
        json: {
          id: bundleId,
          status: "uploaded",
          files: files.map((file, index) => ({
            id: file.id,
            file_order: index,
            media_type: file.media_type,
            sha256: createHash("sha256").update(images[index]).digest("hex"),
            byte_size_original: images[index].length,
          })),
        },
      });
    } else if (url.pathname.includes("/files/")) {
      const index = files.findIndex((file) => url.pathname.includes(file.id));
      controls.downloads += 1;
      if (url.searchParams.get("variant") === "archival") controls.archival.push(files[index].id);
      await route.fulfill({
        headers: {
          ...headers,
          "content-type": "image/jpeg",
          "content-length": String(syntheticJpeg.length),
        },
        body: syntheticJpeg,
      });
    } else if (url.pathname.endsWith(bundleId)) {
      bundleReads += 1;
      await route.fulfill({
        headers,
        json: {
          ...metadata,
          status: "uploaded",
          files:
            bundleReads === 1
              ? orderedFiles.map((file) => ({ ...file, state: "not_processed" }))
              : orderedFiles,
          next_file_order: null,
          pending_proposal_id: null,
        },
      });
    } else
      await route.fulfill({
        headers,
        json: {
          items: controls.uploaded
            ? [
                {
                  ...metadata,
                  status: "uploaded",
                  pending_proposal_id: null,
                  file_count: 3,
                  first_file: orderedFiles[0],
                },
              ]
            : [],
          next_cursor: null,
        },
      });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await expect(
    page.getByText("No receipts yet. Take a photo or upload a file to start.", { exact: true }),
  ).toBeVisible();
  const upload = page.getByLabel("Upload files", { exact: true });
  await expect(upload).not.toHaveAttribute("capture");
  await expect(page.getByLabel("Receipt photo")).toHaveAttribute("capture", "environment");
  await upload.setInputFiles(
    images.map((buffer, index) => ({
      name: ["synthetic-front.png", "synthetic-back.png", "synthetic-third.png"][index],
      mimeType: "image/png",
      buffer,
    })),
  );
  await expect(page.getByText("Files uploaded.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Open untitled receipt", exact: true }).click();
  await expect(page.getByRole("list", { name: "Receipt files" })).toBeVisible();
  await expect(page.getByText("Processing…", { exact: true })).toHaveCount(3);
  await expect(page.getByText("Processing…", { exact: true })).toHaveCount(0);
  expect(bundleReads).toBeGreaterThanOrEqual(2);
  await expect(
    page.getByRole("button", { name: "Move file 1 earlier", exact: true }),
  ).toBeDisabled();
  await expect(page.getByRole("button", { name: "Move file 3 later", exact: true })).toBeDisabled();
  const last = page.getByRole("button", { name: "Move file 3 earlier", exact: true });
  await last.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Moved to position 2 of 3", { exact: true })).toHaveCount(1);
  await expect(
    page.getByRole("button", { name: "Move file 2 earlier", exact: true }),
  ).toBeFocused();
  expect(controls.reorders).toBe(1);
  await page.reload();
  const tile = page.getByRole("button", { name: "Open untitled receipt", exact: true });
  await expect(tile).toContainText("3 files");
  await expect
    .poll(async () =>
      tile
        .locator("img")
        .evaluateAll(
          (elements) =>
            elements.length === 1 &&
            elements.every((element) => (element as HTMLImageElement).naturalWidth > 0),
        ),
    )
    .toBe(true);
  await tile.click();
  const first = page.getByRole("button", { name: "Open file 1", exact: true });
  await first.click();
  const dialog = page.getByRole("dialog", { name: "Receipt image", exact: true });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Close dialog", exact: true })).toBeFocused();
  await expect
    .poll(async () =>
      dialog
        .getByRole("img")
        .evaluate((element) => (element as HTMLImageElement).naturalWidth === 2),
    )
    .toBe(true);
  await expect(dialog.getByRole("button", { name: "Previous image", exact: true })).toBeDisabled();
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByText("File 2 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[2].id);
  await page.keyboard.press("ArrowRight");
  await expect(dialog.getByText("File 3 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[1].id);
  await expect(dialog.getByRole("button", { name: "Next image", exact: true })).toBeDisabled();
  await dialog.getByRole("button", { name: "Previous image", exact: true }).click();
  await expect(dialog.getByText("File 2 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[2].id);
  await dialog.getByRole("button", { name: "Previous image", exact: true }).click();
  await expect(dialog.getByText("File 1 of 3", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Next image", exact: true }).click();
  await page.keyboard.press("ArrowLeft");
  await expect(dialog.getByText("File 1 of 3", { exact: true })).toBeVisible();
  for (let index = 0; index < 5; index += 1) {
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(first).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  expect(controls.uploads).toBe(1);
  expect(controls.downloads > 0 && controls.bearer && controls.multipart).toBe(true);
  expect(controls.cookies).toBe(0);
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

for (const outcome of ["accepted", "rejected"] as const) {
  test(`Receipts count refreshes after a proposal is ${outcome} without a polling loop`, async ({
    page,
    context,
  }) => {
    const { reviewEnvironment } = await import("./proposal-support");
    const e = await reviewEnvironment(page, context);
    await expect(
      page.getByRole("link", { name: "Receipts, 1 to review", exact: true }),
    ).toBeVisible();
    const before = e.controls.reviewCountReads;
    await e.open();
    if (outcome === "accepted") {
      await page.getByRole("button", { name: "Accept", exact: true }).click();
      await expect(page).toHaveURL(/\/transactions\/00000000-0000-4000-8000-000000000601$/);
    } else {
      await page.getByRole("button", { name: "Reject", exact: true }).click();
      await page
        .getByRole("dialog", { name: "Reject proposal?", exact: true })
        .getByRole("button", { name: "Reject", exact: true })
        .click();
      await expect(page.getByText("Draft rejected.", { exact: true })).toBeVisible();
    }
    await expect.poll(() => e.controls.reviewCountReads).toBeGreaterThan(before);
    await expect(page.getByRole("link", { name: "Receipts", exact: true })).toBeVisible();
    await expect(page.locator(".review-count-chip")).toHaveCount(0);
    expect(e.controls.proposalReads).toBe(1);
    expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
  });
}

test("a saved receipt lists its items under the picture and links to its transaction", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const bundleId = "00000000-0000-4000-8000-000000000301";
  const transactionId = "00000000-0000-4000-8000-000000000303";
  const file = {
    id: "00000000-0000-4000-8000-000000000302",
    file_order: 0,
    media_type: "image/png",
    state: "processed",
  };
  const metadata = { id: bundleId, title: "Itemized receipt", created_at: "2026-10-18T12:00:00Z" };
  const errors = observeErrors(page);
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: 1, review: 0, processing: 0, failed: 0, saved: 1 },
      });
    if (url.pathname.includes("/files/"))
      return route.fulfill({
        headers: { ...headers, "content-type": "image/jpeg" },
        body: syntheticJpeg,
      });
    if (url.pathname.endsWith("/items"))
      return route.fulfill({
        headers,
        json: {
          source: "saved",
          transaction_id: transactionId,
          currency: "USD",
          items: [
            {
              description: "Synthetic apples",
              quantity: "2.0000",
              unit_price: "1.7500",
              total_amount: "3.5000",
              category_name: "Groceries",
            },
            {
              description: "Synthetic unknown line",
              quantity: null,
              unit_price: null,
              total_amount: null,
              category_name: null,
            },
          ],
        },
      });
    if (url.pathname.endsWith(bundleId))
      return route.fulfill({
        headers,
        json: {
          ...metadata,
          status: "saved",
          files: [file],
          next_file_order: null,
          pending_proposal_id: null,
        },
      });
    return route.fulfill({
      headers,
      json: {
        items: [
          {
            ...metadata,
            status: "saved",
            pending_proposal_id: null,
            file_count: 1,
            first_file: file,
          },
        ],
        next_cursor: null,
      },
    });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await page.getByRole("button", { name: "Open Itemized receipt", exact: true }).click();
  await expect(page.getByRole("button", { name: "Open file 1", exact: true })).toBeVisible();
  const items = page.getByRole("list", { name: "Receipt items" }).getByRole("listitem");
  await expect(items).toHaveText([
    /^Synthetic apples\s*\$3\.50\s*Groceries$/,
    /^Synthetic unknown line\s*Amount unknown\s*No category$/,
  ]);
  const link = page.getByRole("link", { name: "View transaction", exact: true });
  await expect(link).toHaveAttribute("href", `/transactions/${transactionId}`);
  await link.focus();
  await expect(link).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("deleting a receipt asks first, then returns to the list without it", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const bundleId = "00000000-0000-4000-8000-000000000311";
  const file = {
    id: "00000000-0000-4000-8000-000000000312",
    file_order: 0,
    media_type: "image/png",
    state: "processed",
  };
  const bundle = {
    id: bundleId,
    title: "Synthetic receipt",
    created_at: "2026-10-18T12:00:00Z",
    status: "saved",
    pending_proposal_id: null,
  };
  const errors = observeErrors(page);
  const deletes: string[] = [];
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    const gone = deletes.length > 0;
    if (route.request().method() === "DELETE") {
      deletes.push(url.pathname);
      return route.fulfill({ status: 204, headers });
    }
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: gone ? 0 : 1, review: 0, processing: 0, failed: 0, saved: gone ? 0 : 1 },
      });
    if (url.pathname.endsWith("review-count"))
      return route.fulfill({ headers, json: { count: 0 } });
    if (url.pathname.includes("/files/"))
      return route.fulfill({
        headers: { ...headers, "content-type": "image/jpeg" },
        body: syntheticJpeg,
      });
    if (url.pathname.endsWith("/items"))
      return route.fulfill({
        headers,
        json: { source: "none", transaction_id: null, currency: null, items: [] },
      });
    if (url.pathname.endsWith(bundleId))
      return route.fulfill({
        headers,
        json: { ...bundle, files: [file], next_file_order: null },
      });
    return route.fulfill({
      headers,
      json: {
        items: gone ? [] : [{ ...bundle, file_count: 1, first_file: file }],
        next_cursor: null,
      },
    });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  await page.getByRole("button", { name: "Open Synthetic receipt", exact: true }).click();
  const tile = page.getByRole("button", { name: "Open file 1", exact: true });
  await expect(tile).toBeVisible();
  // The tile has no fill of its own, so no pill-shaped oval shows behind the photo.
  expect(await tile.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
    "rgba(0, 0, 0, 0)",
  );

  await page.getByRole("button", { name: "Delete receipt", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Delete this receipt?" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(dialog).toBeHidden();
  expect(deletes).toEqual([]);

  await page.getByRole("button", { name: "Delete receipt", exact: true }).click();
  await dialog.getByRole("button", { name: "Delete receipt", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Receipt deleted." })).toHaveCount(1);
  expect(deletes).toEqual([expect.stringMatching(new RegExp(`/evidence/bundles/${bundleId}$`))]);
  await expect(
    page.getByRole("button", { name: "Open Synthetic receipt", exact: true }),
  ).toHaveCount(0);
  await expect(page.locator("#receipts-heading")).toBeFocused();
  expect(errors.page + errors.csp).toBe(0);
  expect(errors.sensitive).toBe(false);
});

test("a receipt being read can be cancelled from its card, waiting out photo preparation", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  const bundleId = "00000000-0000-4000-8000-000000000321";
  const file = {
    id: "00000000-0000-4000-8000-000000000322",
    file_order: 0,
    media_type: "image/png",
    state: "not_processed",
  };
  const bundle = {
    id: bundleId,
    title: "Synthetic receipt",
    created_at: "2026-10-18T12:00:00Z",
    status: "preprocessing",
    pending_proposal_id: null,
  };
  const errors = observeErrors(page);
  const deletes: string[] = [];
  let gone = false;
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (route.request().method() === "DELETE") {
      deletes.push(url.pathname);
      // Photo preparation cannot be interrupted, so the first attempt is refused.
      if (deletes.length === 1)
        return route.fulfill({
          status: 409,
          headers,
          json: {
            error: {
              code: "evidence_bundle_busy",
              message: "This receipt is being read. Try again when it finishes.",
              details: {},
            },
          },
        });
      gone = true;
      return route.fulfill({ status: 204, headers });
    }
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: gone ? 0 : 1, review: 0, processing: gone ? 0 : 1, failed: 0, saved: 0 },
      });
    if (url.pathname.endsWith("review-count"))
      return route.fulfill({ headers, json: { count: 0 } });
    if (url.pathname.endsWith(bundleId))
      return route.fulfill({ headers, json: { ...bundle, files: [file], next_file_order: null } });
    return route.fulfill({
      headers,
      json: {
        items: gone ? [] : [{ ...bundle, file_count: 1, first_file: file }],
        next_cursor: null,
      },
    });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  const cancel = page.getByRole("button", { name: "Cancel Synthetic receipt", exact: true });
  await cancel.click();
  const dialog = page.getByRole("dialog", { name: "Cancel this receipt?" });
  await dialog.getByRole("button", { name: "Keep it", exact: true }).click();
  await expect(dialog).toBeHidden();
  expect(deletes).toEqual([]);

  await cancel.click();
  await dialog.getByRole("button", { name: "Cancel receipt", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Cancelling Synthetic receipt", exact: true }),
  ).toBeDisabled();
  await expect(page.getByRole("status").filter({ hasText: "Receipt cancelled." })).toHaveCount(1);
  expect(deletes).toHaveLength(2);
  await expect(
    page.getByRole("button", { name: "Open Synthetic receipt", exact: true }),
  ).toHaveCount(0);
  await expect(page.locator("#receipts-heading")).toBeFocused();
  expect(errors.page + errors.csp).toBe(0);
});

test("an upload in progress can be cancelled and the photos stay ready to resend", async ({
  page,
  context,
}) => {
  const auth = await provider(context);
  await mockMe(context, auth);
  await financialResources(context, auth);
  let posts = 0;
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const url = new URL(route.request().url());
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (route.request().method() === "POST") {
      posts += 1;
      return; // Never answered: the upload stays in flight until cancelled.
    }
    if (url.pathname.endsWith("/counts"))
      return route.fulfill({
        headers,
        json: { all: 0, review: 0, processing: 0, failed: 0, saved: 0 },
      });
    if (url.pathname.endsWith("review-count"))
      return route.fulfill({ headers, json: { count: 0 } });
    return route.fulfill({ headers, json: { items: [], next_cursor: null } });
  });
  await page.goto("/login");
  await login(page);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await page.getByRole("link", { name: "Receipts", exact: true }).click();
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Take a photo", exact: true }).click();
  await (
    await chooser
  ).setFiles({ name: "synthetic.png", mimeType: "image/png", buffer: syntheticPng(47, 93, 80) });
  await page.getByRole("button", { name: "Upload receipt", exact: true }).click();
  await expect(page.getByText("Uploading files…", { exact: true })).toBeVisible();
  expect(posts).toBe(1);
  await page.getByRole("button", { name: "Cancel upload", exact: true }).click();
  await expect(
    page.getByText("Upload cancelled. If the receipt still appears below, cancel it there.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText("Uploading files…", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("img", { name: "Photo 1", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload receipt", exact: true })).toBeEnabled();
});
