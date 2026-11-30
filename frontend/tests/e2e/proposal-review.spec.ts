import { expect, test } from "./auth-support";
import { reviewEnvironment } from "./proposal-support";
import { fallbackId, financialValuesAbsentFromPersistence } from "./transaction-support";

test("a long receipt is photographed in parts and sent as one receipt", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context, { capture: true });
  const tray = page.getByRole("list", { name: "Photos for this receipt", exact: true });
  for (const part of ["top", "middle", "bottom"]) {
    const chooser = page.waitForEvent("filechooser");
    await page
      .getByRole("button", { name: part === "top" ? "Take a photo" : "Add another photo" })
      .click();
    await (
      await chooser
    ).setFiles({ name: `synthetic-${part}.png`, mimeType: "image/png", buffer: e.image });
  }
  await expect(tray.getByRole("img")).toHaveCount(3);
  await expect(page.getByText("3 photos for this receipt.", { exact: false })).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload files", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Remove photo 2", exact: true }).click();
  await expect(tray.getByRole("img")).toHaveCount(2);
  await expect(page.getByRole("button", { name: "Add another photo" })).toBeFocused();
  expect(e.controls.uploads).toEqual([]);
  await page.getByRole("button", { name: "Upload receipt", exact: true }).click();
  await expect(page.getByText("In progress", { exact: true })).toBeVisible();
  expect(e.controls.uploads).toEqual([["synthetic-top.png", "synthetic-bottom.png"]]);
  await expect(tray).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Take a photo", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload files", exact: true })).toBeVisible();
});

test("discarding camera shots uploads nothing", async ({ page, context }) => {
  const e = await reviewEnvironment(page, context, { capture: true });
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Take a photo", exact: true }).click();
  await (
    await chooser
  ).setFiles({ name: "synthetic-camera.png", mimeType: "image/png", buffer: e.image });
  await page.getByRole("button", { name: "Discard", exact: true }).click();
  await expect(page.getByRole("list", { name: "Photos for this receipt" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Take a photo", exact: true })).toBeVisible();
  expect(e.controls.uploads).toEqual([]);
});

test("camera capture processes a receipt, corrections accept exact money once and show returned transaction", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context, { capture: true });
  await expect(
    page.getByText("No receipts yet. Take a photo or upload a file to start.", { exact: true }),
  ).toBeVisible();
  const camera = page.getByLabel("Receipt photo", { exact: true });
  await expect(camera).toHaveAttribute("capture", "environment");
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Take a photo", exact: true }).click();
  await (
    await chooser
  ).setFiles({ name: "synthetic-camera.png", mimeType: "image/png", buffer: e.image });
  await expect(page.getByRole("img", { name: "Photo 1", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Upload receipt", exact: true })).toBeFocused();
  await page.getByRole("button", { name: "Upload receipt", exact: true }).click();
  await expect(page.getByText("In progress", { exact: true })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Check Synthetic receipt", exact: true }),
  ).toBeVisible();
  await e.open();
  const form = page.getByRole("form", { name: "Proposal review" });
  await expect(form.getByLabel("Amount", { exact: true })).toHaveValue("54.7525");
  await expect(form.getByLabel("Category", { exact: true })).toHaveValue(fallbackId);
  await form.getByLabel("Amount", { exact: true }).fill("18.1250");
  await form.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Transaction", exact: true })).toBeVisible();
  await expect(
    // The detail page shows the merchant in its header and in the Merchant field.
    page.getByText("Server returned merchant", { exact: true }).first(),
  ).toBeVisible();
  expect(e.controls.writes).toHaveLength(1);
  expect(e.controls.writes[0].body).toMatchObject({
    amount: "18.1250",
    allocations: [{ category_id: fallbackId, amount: "18.1250" }],
  });
  expect(e.resources.writes).toEqual([]);
  await financialValuesAbsentFromPersistence(page, ["Synthetic grocer", "18.1250"]);
  expect(e.errors).toEqual({ page: 0, csp: 0, sensitive: false });
});

test("pending list uses one page, no proposal fan-out; Unclassified accepts without item cleanup", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  expect(e.controls.listReads).toBe(2);
  expect(e.controls.bundleReads).toBe(0);
  expect(e.controls.proposalReads).toBe(0);
  await e.open();
  await expect(
    page.getByText("Unclassified is allowed; you can accept this allocation."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: /item/i })).toHaveCount(0);
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page).toHaveURL(/\/transactions\/00000000-0000-4000-8000-000000000601$/);
  expect(e.controls.acceptStatuses).toEqual([201]);
  expect(e.resources.writes).toEqual([]);
});

test("Reject cancel, confirmation and uncertain replay retain receipt files", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  await e.open();
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  const confirm = page.getByRole("dialog", { name: "Reject proposal?", exact: true });
  await confirm.getByRole("button", { name: "Cancel", exact: true }).click();
  expect(e.controls.writes).toEqual([]);
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  e.controls.rejectFailure = "503";
  await confirm.getByRole("button", { name: "Reject", exact: true }).click();
  const retry = page.getByRole("button", { name: "Retry rejection", exact: true });
  await expect(retry).toBeEnabled();
  await retry.click();
  await expect(page.getByText("Draft rejected.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Check Synthetic receipt" })).toHaveCount(0);
  await page.getByRole("button", { name: "View files", exact: true }).click();
  await expect(page.getByRole("list", { name: "Receipt files" })).toBeVisible();
  expect(e.controls.writes.map((w) => w.body)).toEqual([null, null]);
});

for (const failure of ["offline", "503", "malformed"] as const)
  test(`${failure} acceptance replays immutable body and receives concurrent 200 winner`, async ({
    page,
    context,
  }) => {
    const e = await reviewEnvironment(page, context);
    await e.open();
    await page.getByLabel("Merchant", { exact: true }).fill("Reviewed synthetic merchant");
    e.controls.acceptFailure = failure;
    await page.getByRole("button", { name: "Accept", exact: true }).click();
    const retry = page.getByRole("button", { name: "Check acceptance", exact: true });
    await expect(retry).toBeEnabled();
    await expect(page.getByLabel("Merchant", { exact: true })).toBeDisabled();
    await retry.click();
    await expect(
      // The detail page shows the merchant in its header and in the Merchant field.
      page.getByText("Server returned merchant", { exact: true }).first(),
    ).toBeVisible();
    expect(e.controls.writes).toHaveLength(2);
    expect(e.controls.writes[1]).toEqual(e.controls.writes[0]);
    expect(e.controls.acceptStatuses).toEqual([201, 200]);
    expect(e.resources.writes).toEqual([]);
  });

test("409 preserves corrections, disables stale actions and explicitly reloads read-only accepted state", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  await e.open();
  await page.getByLabel("Merchant", { exact: true }).fill("Keep correction");
  e.controls.acceptFailure = "409";
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("button", { name: "Accept", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Reload proposal status", exact: true }).click();
  await expect(page.getByRole("link", { name: "View history", exact: true })).toBeVisible();
  await expect(page.getByLabel("Merchant", { exact: true })).toHaveValue("Keep correction");
  expect(e.controls.writes).toHaveLength(1);
});

test("missing fields and invalid allocations block acceptance without guessing facts", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  Object.assign(e.controls.proposal.candidate.transaction, {
    occurred_on: null,
    direction: null,
    transaction_kind: null,
    currency: null,
  });
  await e.open();
  await expect(page.getByLabel("Date", { exact: true })).toHaveValue("");
  await expect(page.getByRole("radio", { name: "Out", exact: true })).not.toBeChecked();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByRole("alert", { name: "Review transaction", exact: true })).toBeFocused();
  expect(e.controls.writes).toEqual([]);
  await page.getByRole("radio", { name: "Out", exact: true }).check();
  await page.getByLabel("Kind", { exact: true }).selectOption("purchase");
  await page.getByLabel("Currency", { exact: true }).selectOption("USD");
  await page.getByLabel("Date", { exact: true }).fill("2026-10-18");
  await page.getByRole("button", { name: "Split", exact: true }).click();
  await page.getByLabel("Allocation amount 1", { exact: true }).fill("1");
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(
    page.getByText("The split must add up to the total exactly.", {
      exact: false,
    }),
  ).toBeVisible();
  expect(e.controls.writes).toEqual([]);
});

test("viewer inspects proposal and images without capture or write actions", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context, { viewer: true });
  await expect(page.getByLabel("Receipt photo")).toHaveCount(0);
  await e.open();
  await expect(page.getByRole("button", { name: "Accept", exact: true })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Reject", exact: true })).toBeDisabled();
  expect(e.controls.writes).toEqual([]);
});

for (const resource of ["proposal", "bundle", "image"] as const)
  test(`unrelated-ledger ${resource} 404 is neutral and never exposes private content`, async ({
    page,
    context,
  }) => {
    const e = await reviewEnvironment(page, context);
    e.controls.proposalMissing = resource === "proposal";
    e.controls.bundleMissing = resource === "bundle";
    e.controls.imageMissing = resource === "image";
    await e.open();
    if (resource === "image") {
      await expect(
        page
          .getByRole("dialog", { name: "Review receipt", exact: true })
          .getByText("Preview unavailable", { exact: true }),
      ).toBeVisible();
      await expect(page.getByRole("form", { name: "Proposal review" })).toBeVisible();
    } else {
      await expect(page.getByText("This proposal is unavailable.", { exact: true })).toBeVisible();
      await expect(page.getByRole("form", { name: "Proposal review" })).toHaveCount(0);
    }
    await expect(page.getByText("proposal-private-sentinel")).toHaveCount(0);
    expect(e.controls.writes).toEqual([]);
  });

test("desktop comparison and phone detents preserve edits, focus, nested Escape and 320px layout", async ({
  page,
  context,
}, info) => {
  const e = await reviewEnvironment(page, context);
  await e.open();
  const dialog = page.getByRole("dialog", { name: "Review receipt", exact: true });
  if (info.project.name.startsWith("desktop")) {
    const image = await dialog.locator(".proposal-receipt").boundingBox();
    const form = await dialog.locator(".proposal-editor").boundingBox();
    expect(image!.x + image!.width).toBeLessThanOrEqual(form!.x);
  } else {
    const size = dialog.getByLabel("Review size");
    await expect(size).toHaveValue("1");
    for (const value of ["0", "1", "2"]) {
      await size.selectOption(value);
      await expect(size).toHaveValue(value);
      await expect(dialog.getByRole("button", { name: "Close dialog" })).toBeVisible();
    }
    const grip = await dialog.locator(".review-grip").boundingBox();
    await page.mouse.move(grip!.x + grip!.width / 2, grip!.y + grip!.height / 2);
    await page.mouse.down();
    await page.mouse.move(grip!.x + grip!.width / 2, grip!.y + 160, { steps: 6 });
    await page.mouse.up();
    await page.setViewportSize({ width: 320, height: 640 });
    await size.selectOption("1");
    await dialog.getByLabel("Merchant", { exact: true }).focus();
    await expect(size).toHaveValue("2");
    await page.setViewportSize({ width: 320, height: 420 });
    await expect(dialog.getByRole("button", { name: "Accept", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
  await dialog.getByLabel("Merchant", { exact: true }).fill("Retain edit");
  await dialog.getByRole("button", { name: "Close dialog" }).click();
  const discard = page.getByRole("dialog", { name: "Discard this draft?", exact: true });
  await expect(discard).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(discard).not.toBeVisible();
  await expect(dialog.getByLabel("Merchant", { exact: true })).toHaveValue("Retain edit");
  await dialog.getByRole("button", { name: "Close dialog" }).click();
  await discard.getByRole("button", { name: "Discard draft", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Check Synthetic receipt", exact: true }),
  ).toBeFocused();
});

test("reduced motion and transparency keep review stationary with reachable controls", async ({
  page,
  context,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const cdp = await context.newCDPSession(page);
  await cdp.send("Emulation.setEmulatedMedia", {
    features: [
      { name: "prefers-reduced-motion", value: "reduce" },
      { name: "prefers-reduced-transparency", value: "reduce" },
    ],
  });
  const e = await reviewEnvironment(page, context);
  await e.open();
  const dialog = page.getByRole("dialog", { name: "Review receipt", exact: true });
  await expect(dialog).toHaveCSS("backdrop-filter", "none");
  await expect(dialog).toHaveCSS("animation-name", "none");
  await expect(dialog).toHaveCSS("transition-duration", "0s");
  if (page.viewportSize()!.width < 1024) {
    await dialog.getByLabel("Review size").selectOption("2");
    await expect(dialog.getByRole("button", { name: "Accept", exact: true })).toBeVisible();
  }
});

test("long corrections and maximum exact amount fit the full sheet at 320px", async ({
  page,
  context,
}) => {
  const e = await reviewEnvironment(page, context);
  e.controls.proposal.candidate.transaction.merchant_display_name =
    "Synthetic " + "long merchant ".repeat(16);
  e.controls.proposal.candidate.transaction.amount = "999999999999999.9999";
  e.controls.proposal.candidate.allocations[0].amount = "999999999999999.9999";
  await page.setViewportSize({ width: 320, height: 640 });
  await e.open();
  await page.getByLabel("Review size").selectOption("2");
  await expect(page.getByLabel("Amount", { exact: true })).toHaveValue("999999999999999.9999");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(page.getByRole("button", { name: "Accept", exact: true })).toBeVisible();
});
