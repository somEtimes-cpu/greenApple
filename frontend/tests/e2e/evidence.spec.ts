import { createHash } from "node:crypto";
import { deflateSync } from "node:zlib";
import { actor, expect, login, mockMe, observeErrors, provider, test } from "./auth-support";
import { financialResources } from "./transaction-support";

// Generated colored pixels only; no receipt, image fixture or browser artifact is retained.
function syntheticPng(red: number, green: number, blue: number): Buffer {
  function chunk(type: string, data: Buffer) {
    const name = Buffer.from(type); const content = Buffer.concat([name, data]);
    let crc = 0xffffffff;
    for (const byte of content) { crc ^= byte; for (let bit = 0; bit < 8; bit += 1) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0); }
    const length = Buffer.alloc(4); length.writeUInt32BE(data.length);
    const checksum = Buffer.alloc(4); checksum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
    return Buffer.concat([length, content, checksum]);
  }
  const header = Buffer.alloc(13); header.writeUInt32BE(2, 0); header.writeUInt32BE(2, 4); header[8] = 8; header[9] = 2;
  const row = Buffer.from([0, red, green, blue, red, green, blue]);
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", header), chunk("IDAT", deflateSync(Buffer.concat([row, row]))), chunk("IEND", Buffer.alloc(0))]);
}

test("three synthetic images reorder persistently with responsive keyboard viewing", async ({ page, context }) => {
  const auth = await provider(context); await mockMe(context, auth); await financialResources(context, auth);
  const images = [syntheticPng(47, 93, 80), syntheticPng(154, 107, 18), syntheticPng(179, 65, 46)];
  const bundleId = "00000000-0000-4000-8000-000000000101";
  const files = images.map((_, index) => ({ id: `00000000-0000-4000-8000-00000000011${index}`, file_order: index, media_type: "image/png", state: "processed" }));
  let orderedFiles = [...files];
  const metadata = { id: bundleId, title: null, created_at: "2026-10-18T12:00:00Z" };
  const controls = { uploaded: false, uploads: 0, reorders: 0, downloads: 0, archival: [] as string[], bearer: true, cookies: 0, multipart: true };
  const errors = observeErrors(page, () => ["synthetic-front.png", "synthetic-back.png", "synthetic-third.png"]);
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/evidence\//, async (route) => {
    const request = route.request(); const url = new URL(request.url());
    const bearer = request.headers().authorization ?? "";
    controls.bearer &&= bearer.startsWith("Bearer ") && auth.issuedTokens.has(bearer.slice(7));
    if (request.headers().cookie) controls.cookies += 1;
    const headers = { "cache-control": "no-store", "x-content-type-options": "nosniff" };
    if (request.method() === "PUT" && url.pathname.endsWith("/order")) {
      const ids = request.postDataJSON().file_ids as string[];
      expect(ids).toEqual([files[0].id, files[2].id, files[1].id]);
      controls.reorders += 1;
      orderedFiles = ids.map((id, file_order) => ({ ...files.find((file) => file.id === id)!, file_order }));
      await route.fulfill({ headers, json: { ...metadata, status: "uploaded", files: orderedFiles, next_file_order: null } });
    } else if (request.method() === "POST") {
      controls.uploads += 1; controls.uploaded = true;
      controls.multipart &&= request.headers()["content-type"].startsWith("multipart/form-data; boundary=") &&
        (request.postDataBuffer()?.toString("latin1").match(/name="files"/g)?.length === 3);
      await route.fulfill({ status: 201, headers, json: { id: bundleId, status: "uploaded", files: files.map((file, index) => ({ id: file.id, file_order: index, media_type: file.media_type, sha256: createHash("sha256").update(images[index]).digest("hex"), byte_size_original: images[index].length })) } });
    } else if (url.pathname.includes("/files/")) {
      const index = files.findIndex((file) => url.pathname.includes(file.id)); controls.downloads += 1;
      if (url.searchParams.get("variant") === "archival") controls.archival.push(files[index].id);
      await route.fulfill({ headers: { ...headers, "content-type": "image/png", "content-length": String(images[index].length) }, body: images[index] });
    } else if (url.pathname.endsWith(bundleId)) await route.fulfill({ headers, json: { ...metadata, status: "uploaded", files: orderedFiles, next_file_order: null } });
    else await route.fulfill({ headers, json: { items: controls.uploaded ? [{ ...metadata, file_count: 3, first_file: orderedFiles[0] }] : [], next_cursor: null } });
  });
  await page.goto("/login"); await login(page);
  await page.getByRole("button", { name: `Open ledger: ${actor.ledgerName}`, exact: true }).click();
  await page.getByRole("link", { name: "Evidence", exact: true }).click();
  await expect(page.getByText("No evidence yet", { exact: true })).toBeVisible();
  const upload = page.getByLabel("Add evidence", { exact: true });
  await expect(upload).toHaveAttribute("capture", "environment");
  await upload.setInputFiles(images.map((buffer, index) => ({ name: ["synthetic-front.png", "synthetic-back.png", "synthetic-third.png"][index], mimeType: "image/png", buffer })));
  await expect(page.getByText("Evidence uploaded.", { exact: true })).toBeVisible();
  await expect(page.getByRole("list", { name: "Evidence files" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Move file 1 earlier", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Move file 3 later", exact: true })).toBeDisabled();
  const last = page.getByRole("button", { name: "Move file 3 earlier", exact: true });
  await last.focus(); await page.keyboard.press("Enter");
  await expect(page.getByText("Moved to position 2 of 3", { exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Move file 2 earlier", exact: true })).toBeFocused();
  expect(controls.reorders).toBe(1);
  await page.reload();
  const tile = page.getByRole("button", { name: "Open evidence bundle", exact: true });
  await expect(tile).toContainText("3 files");
  await expect.poll(async () => tile.locator("img").evaluateAll((elements) => elements.length === 1 && elements.every((element) => (element as HTMLImageElement).naturalWidth > 0))).toBe(true);
  await tile.click();
  const first = page.getByRole("button", { name: "Open file 1", exact: true }); await first.click();
  const dialog = page.getByRole("dialog", { name: "Evidence image", exact: true });
  await expect(dialog).toBeVisible(); await expect(dialog.getByRole("button", { name: "Close dialog", exact: true })).toBeFocused();
  await expect.poll(async () => dialog.getByRole("img").evaluate((element) => (element as HTMLImageElement).naturalWidth === 2)).toBe(true);
  await expect(dialog.getByRole("button", { name: "Previous image", exact: true })).toBeDisabled();
  await page.keyboard.press("ArrowRight"); await expect(dialog.getByText("File 2 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[2].id);
  await page.keyboard.press("ArrowRight"); await expect(dialog.getByText("File 3 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[1].id);
  await expect(dialog.getByRole("button", { name: "Next image", exact: true })).toBeDisabled();
  await dialog.getByRole("button", { name: "Previous image", exact: true }).click(); await expect(dialog.getByText("File 2 of 3", { exact: true })).toBeVisible();
  await expect.poll(() => controls.archival.at(-1)).toBe(files[2].id);
  await dialog.getByRole("button", { name: "Previous image", exact: true }).click(); await expect(dialog.getByText("File 1 of 3", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Next image", exact: true }).click(); await page.keyboard.press("ArrowLeft");
  await expect(dialog.getByText("File 1 of 3", { exact: true })).toBeVisible();
  for (let index = 0; index < 5; index += 1) { await page.keyboard.press("Tab"); expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true); }
  await page.keyboard.press("Escape"); await expect(dialog).toHaveCount(0); await expect(first).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  expect(controls.uploads).toBe(1); expect(controls.downloads > 0 && controls.bearer && controls.multipart).toBe(true); expect(controls.cookies).toBe(0);
  expect(errors.page + errors.csp).toBe(0); expect(errors.sensitive).toBe(false);
});
