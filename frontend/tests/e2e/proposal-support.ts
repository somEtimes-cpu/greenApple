// Synthetic proposal and references only; no provider or private receipt data.
import type { ProposalView } from "../../features/proposals/contracts";
export const proposalId = "00000000-0000-4000-8000-000000000301";
export const receiptId = "00000000-0000-4000-8000-000000000003";
export const fallback = {
  id: "00000000-0000-4000-8000-000000000302",
  name: "Unclassified",
  direction_scope: "both" as const,
  is_active: true,
  is_system: true,
  sort_order: 0,
  created_at: "2026-10-18T12:00:00Z",
  updated_at: "2026-10-18T12:00:00Z",
};
export function proposalFixture() {
  return {
    id: proposalId,
    evidence_bundle_id: receiptId,
    origin: "evidence",
    status: "pending",
    requires_review: true,
    overall_confidence: "0.75",
    created_at: "2026-10-18T12:00:00Z",
    candidate: {
      transaction: {
        direction: "outflow",
        transaction_kind: "purchase",
        amount: "54.7525",
        currency: "USD",
        occurred_on: "2026-10-18",
        merchant_display_name: "Synthetic grocer",
        source_name: null,
        payment_method_hint: "Synthetic card",
        notes: null,
      },
      allocations: [
        {
          category_id: null,
          category_name: "Unclassified",
          amount: "54.7525",
          confidence: "0.5",
          rationale_code: "unclassified",
        },
      ],
      items: [] as ProposalView["candidate"]["items"],
      candidate_reimbursement_group_ids: [],
      overall_confidence: "0.75",
      needs_review: true,
      review_reasons: ["unclassified"],
    },
  };
}

export async function reviewEnvironment(
  page: import("@playwright/test").Page,
  context: import("@playwright/test").BrowserContext,
  options: { viewer?: boolean; capture?: boolean } = {},
) {
  const { provider, mockMe, me, login, expect, observeErrors } = await import("./auth-support");
  const { financialResources, saved } = await import("./transaction-support");
  const { syntheticJpeg, syntheticPng } = await import("./evidence-support");
  const auth = await provider(context);
  await mockMe(context, auth);
  if (options.viewer)
    await context.route("**/api/v1/me", (route) =>
      route.fulfill({
        headers: { "cache-control": "no-store" },
        json: { ...me(), ledgers: me().ledgers.map((l) => ({ ...l, role: "viewer" })) },
      }),
    );
  const resources = await financialResources(context, auth);
  const proposal = proposalFixture();
  const image = syntheticPng(47, 93, 80);
  const files = [0, 1].map((i) => ({
    id: `00000000-0000-4000-8000-00000000050${i}`,
    file_order: i,
    media_type: "image/png",
    state: "processed",
  }));
  const controls = {
    proposal,
    exists: !options.capture,
    uploads: [] as string[][],
    processing: false,
    processingReads: 0,
    listReads: 0,
    bundleReads: 0,
    proposalReads: 0,
    reviewCountReads: 0,
    imageReads: 0,
    proposalMissing: false,
    bundleMissing: false,
    imageMissing: false,
    acceptFailure: null as "offline" | "503" | "409" | "malformed" | null,
    rejectFailure: null as "offline" | "503" | null,
    writes: [] as { path: string; body: unknown }[],
    acceptStatuses: [] as number[],
    reprocess: 0,
  };
  const errors = observeErrors(page, () => ["proposal-private-sentinel"]);
  let accepted: ReturnType<typeof saved> | null = null;
  await context.route(/\/api\/v1\/ledgers\/[^/]+\/(?:evidence|proposals)\//, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    expect(auth.issuedTokens.has((request.headers().authorization ?? "").slice(7))).toBe(true);
    expect(request.headers().cookie).toBeUndefined();
    const headers = { "cache-control": "no-store", "retry-after": "1" };
    const fail = (status: number, code = "not_found") =>
      route.fulfill({
        status,
        headers,
        json: { error: { code, message: "proposal-private-sentinel", details: {} } },
      });
    const status = controls.processing
      ? "interpreting"
      : proposal.status === "accepted"
        ? "saved"
        : "review_required";
    const summary = {
      id: receiptId,
      title: "Synthetic receipt",
      created_at: proposal.created_at,
      file_count: files.length,
      first_file: files[0],
      status,
      pending_proposal_id:
        !controls.processing && proposal.status === "pending" ? proposalId : null,
    };
    if (url.pathname.endsWith("/review-count")) {
      controls.reviewCountReads++;
      return route.fulfill({
        headers,
        json: {
          count: controls.exists && proposal.status === "pending" && !controls.processing ? 1 : 0,
        },
      });
    }
    if (url.pathname.endsWith("/bundles/counts")) {
      return route.fulfill({
        headers,
        json: {
          all: controls.exists ? 1 : 0,
          review: controls.exists && proposal.status === "pending" && !controls.processing ? 1 : 0,
          processing: controls.exists && controls.processing ? 1 : 0,
          failed: 0,
          saved: controls.exists && proposal.status === "accepted" ? 1 : 0,
        },
      });
    }
    if (url.pathname.includes("/proposals/")) {
      if (request.method() === "GET") {
        controls.proposalReads++;
        if (controls.proposalMissing) return fail(404);
        return route.fulfill({ headers, json: proposal });
      }
      controls.writes.push({
        path: url.pathname,
        body: request.postData() === null ? null : request.postDataJSON(),
      });
      if (options.viewer) return fail(403, "insufficient_ledger_role");
      if (url.pathname.endsWith("/accept")) {
        const failure = controls.acceptFailure;
        controls.acceptFailure = null;
        if (failure === "409") {
          proposal.status = "accepted";
          return fail(409, "proposal_state_conflict");
        }
        if (proposal.status === "rejected") return fail(409, "proposal_state_conflict");
        const replay = !!accepted;
        if (!accepted) {
          accepted = saved({
            ...request.postDataJSON(),
            id: "00000000-0000-4000-8000-000000000601",
            merchant_display_name: "Server returned merchant",
            items: proposal.candidate.items.map((item, item_order) => {
              const confirmed = (request.postDataJSON().items ?? []).find(
                (row: { item_order: number }) => row.item_order === item_order,
              );
              return {
                id: `00000000-0000-4000-8000-${String(700 + item_order).padStart(12, "0")}`,
                item_order,
                raw_description: item.description,
                quantity: item.quantity ?? null,
                unit_price: item.unit_price ?? null,
                total_amount: item.total_amount ?? null,
                category_id: confirmed ? confirmed.category_id : (item.category_id ?? null),
                user_confirmed: !!confirmed,
              };
            }),
          });
          resources.records.push(accepted);
        }
        proposal.status = "accepted";
        controls.acceptStatuses.push(replay ? 200 : 201);
        if (failure === "offline") return route.abort("failed");
        if (failure === "503") return fail(503, "proposal_unavailable");
        if (failure === "malformed") return route.fulfill({ headers, json: { id: accepted.id } });
        return route.fulfill({ status: replay ? 200 : 201, headers, json: accepted });
      }
      expect(request.postData()).toBeNull();
      proposal.status = "rejected";
      const failure = controls.rejectFailure;
      controls.rejectFailure = null;
      if (failure === "offline") return route.abort("failed");
      if (failure === "503") return fail(503, "proposal_unavailable");
      return route.fulfill({ headers, json: proposal });
    }
    if (url.pathname.endsWith("/process")) {
      controls.reprocess++;
      controls.processing = true;
      controls.processingReads = 0;
      return route.fulfill({ status: 202, headers, json: { id: receiptId, status: "queued" } });
    }
    if (url.pathname.includes("/files/")) {
      controls.imageReads++;
      if (controls.imageMissing) return fail(404);
      return route.fulfill({
        headers: { ...headers, "content-type": "image/jpeg" },
        body: syntheticJpeg,
      });
    }
    if (request.method() === "POST") {
      controls.uploads.push(
        Array.from(
          (request.postDataBuffer()?.toString("latin1") ?? "").matchAll(/filename="([^"]+)"/g),
          (match) => match[1],
        ),
      );
      controls.exists = true;
      controls.processing = true;
      controls.processingReads = 0;
      return route.fulfill({
        status: 201,
        headers,
        json: {
          id: receiptId,
          status: "uploaded",
          files: files.slice(0, 1).map((f) => ({
            ...f,
            state: undefined,
            sha256: "a".repeat(64),
            byte_size_original: image.length,
          })),
        },
      });
    }
    if (url.pathname.endsWith(receiptId)) {
      controls.bundleReads++;
      if (controls.bundleMissing) return fail(404);
      if (controls.processing && ++controls.processingReads >= 2) controls.processing = false;
      return route.fulfill({
        headers,
        json: {
          id: receiptId,
          title: summary.title,
          created_at: summary.created_at,
          status: controls.processing
            ? "interpreting"
            : proposal.status === "accepted"
              ? "saved"
              : "review_required",
          pending_proposal_id:
            !controls.processing && proposal.status === "pending" ? proposalId : null,
          files,
          next_file_order: null,
        },
      });
    }
    controls.listReads++;
    return route.fulfill({
      headers,
      json: { items: controls.exists ? [summary] : [], next_cursor: null },
    });
  });
  await page.goto("/login");
  await login(page);
  await expect(page.getByRole("heading", { name: "Today", level: 1 })).toBeVisible();
  await expect(page.locator(".today-skeleton")).toHaveCount(0);
  await page.getByRole("link", { name: "History", exact: true }).filter({ visible: true }).click();
  await expect(page.getByRole("heading", { name: "History", exact: true })).toBeVisible();
  await page
    .locator(".desktop-navigation, .mobile-navigation")
    .getByRole("link", { name: /^(Receipts|Add receipt)(?:, 1 to review)?$/ })
    .filter({ visible: true })
    .click();
  await expect(
    options.capture
      ? page.getByText("No receipts yet. Take a photo or upload a file to start.", { exact: true })
      : page.getByRole("button", { name: "Check Synthetic receipt", exact: true }),
  ).toBeVisible();
  return {
    controls,
    resources,
    errors,
    image,
    open: async () => {
      await page.getByRole("button", { name: "Check Synthetic receipt", exact: true }).click();
      await expect(page.getByRole("dialog", { name: "Review receipt", exact: true })).toBeVisible();
    },
  };
}
