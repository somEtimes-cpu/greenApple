"use client";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Dialog } from "../../components/ui/dialog";
import { MagneticSheet } from "../../components/ui/magnetic-sheet";
import { InlineNotice } from "../../components/ui/inline-notice";
import {
  useWorkspaceScope,
  useTransactionWorkspace,
  useReadCooldown,
} from "../transactions/workspace";
import { TransactionDraftForm } from "../transactions/transaction-draft-form";
import { ItemsSection } from "../transactions/items-section";
import { ConfirmDialog } from "../transactions/confirm-dialog";
import { withViewTransition } from "../../lib/navigation-transition";
import { historyCapture } from "../transactions/history-motion";
import { cancelReceiptMotion, receiptCapture, reviewSurface } from "../evidence/receipt-motion";
import { markSavedTransaction } from "../transactions/saved-wash";
import { useEvidence } from "../evidence/provider";
import type { EvidenceSummary, EvidenceFile } from "../evidence/contracts";
import { closedReview, createProposalReviewController } from "./controller";
import { isProposalDirty, proposalHints } from "./draft";
import type { ProposalView } from "./contracts";

type ReviewActions = {
  onClose: () => void;
  onSettled: (outcome: "accepted" | "rejected") => void;
};
type ReceiptReviewProps = ReviewActions & {
  bundle: Pick<EvidenceSummary, "id" | "pending_proposal_id">;
  renderImage: (file: EvidenceFile) => ReactNode;
};
export function ProposalReview(
  props: ReceiptReviewProps | (ReviewActions & { proposal: ProposalView }),
) {
  return "bundle" in props ? (
    <ReceiptReview {...props} />
  ) : (
    <ReviewBody
      {...props}
      bundle={{ id: null, pending_proposal_id: props.proposal.id }}
      initialProposal={props.proposal}
      evidence={null}
    />
  );
}
function ReceiptReview(props: ReceiptReviewProps) {
  const evidence = useEvidence();
  return <ReviewBody {...props} evidence={evidence} />;
}
function ReviewBody({
  bundle: requestedBundle,
  onClose,
  onSettled,
  renderImage,
  initialProposal,
  evidence,
}: ReviewActions & {
  bundle: { id: string | null; pending_proposal_id: string | null };
  renderImage?: (file: EvidenceFile) => ReactNode;
  initialProposal?: ProposalView;
  evidence: ReturnType<typeof useEvidence> | null;
}) {
  const [bundle] = useState(requestedBundle);
  const opened = useRef(false);
  const closing = useRef(false);
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const workspace = useTransactionWorkspace();
  const router = useRouter();
  const openBundle = evidence?.openBundle;
  const [needsBundle] = useState(
    !!evidence &&
      (evidence.state.bundle.tag !== "ready" || evidence.state.bundle.data.id !== bundle.id),
  );
  const [controller] = useState(() => createProposalReviewController(auth, scope));
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    () => closedReview,
  );
  const [lastDraft, setLastDraft] = useState(state.draft);
  if (
    ((state.draft && state.action !== "settled") || state.tag === "closed") &&
    state.draft !== lastDraft
  )
    setLastDraft(state.draft);
  // Keep the confirmed form in the old snapshot; the controller has already cleared its draft.
  const visibleDraft = state.action === "settled" ? lastDraft : state.draft;
  const [confirmation, setConfirmation] = useState<"discard" | "reject" | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [index, setIndex] = useState(0);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const requestedKey = `${requestedBundle.id}:${requestedBundle.pending_proposal_id}`;
  const [lastRequest, setLastRequest] = useState(requestedKey);
  if (lastRequest !== requestedKey) {
    setLastRequest(requestedKey);
    setConfirmation("discard");
  }
  const cooling = useReadCooldown(state.retryAt);
  const categoriesCooling = useReadCooldown(
    workspace.state.refs.categories.tag === "failed" ? workspace.state.refs.categories.retryAt : 0,
  );
  useLayoutEffect(() => controller.connect(), [controller]);
  useEffect(() => {
    if (bundle.pending_proposal_id)
      void controller.open(bundle.id, bundle.pending_proposal_id, initialProposal);
    // Let the native dialog capture its opener before the list becomes bundle detail.
    if (needsBundle && bundle.id) void openBundle?.(bundle.id);
  }, [controller, bundle.id, bundle.pending_proposal_id, needsBundle, openBundle, initialProposal]);
  useEffect(() => {
    if (workspace.state.refs.categories.tag === "ready")
      controller.initializeDraft(workspace.state.refs.categories.data);
  }, [controller, workspace.state.refs.categories, state.proposal]);
  const bundleFailed = evidence?.state.bundle.tag === "failed";
  useEffect(() => {
    if (state.tag !== "closed") opened.current = true;
    else if (opened.current && !closing.current && !bundleFailed) {
      closing.current = true;
      onClose();
    }
  }, [state.tag, onClose, bundleFailed]);
  const busy = state.action === "submitting";
  useEffect(() => {
    if (bundleFailed) controller.close();
  }, [bundleFailed, controller]);
  const unavailable = state.tag === "unavailable" || bundleFailed;
  const detail =
    evidence?.state.bundle.tag === "ready" && evidence.state.bundle.data.id === bundle.id
      ? evidence.state.bundle.data
      : null;
  const disabled =
    (!!bundle.id && !detail) ||
    state.readOnly ||
    state.proposal?.status !== "pending" ||
    state.action !== "idle" ||
    state.tag !== "ready";
  function dismiss() {
    closing.current = true;
    withViewTransition(
      () => {
        if (controller.close()) onClose();
      },
      receiptCapture({
        id: bundle.id ?? undefined,
        origin: reviewSurface(),
        destination: bundle.id ? "card" : "composer",
        target: document.querySelector<HTMLElement>(".describe-entry"),
      }),
    );
  }
  function close() {
    if (busy) {
      setAnnouncement("Please wait for the proposal action to finish.");
      return;
    }
    if (
      state.draft &&
      state.initial &&
      (isProposalDirty(state.draft, state.initial) ||
        state.confirmedItems.length > 0 ||
        state.action === "uncertain")
    ) {
      setTrigger(document.activeElement as HTMLElement);
      setConfirmation("discard");
      return;
    }
    dismiss();
  }
  function settled() {
    const latest = controller.getSnapshot();
    if (latest.action !== "settled") return;
    closing.current = true;
    const owner = scope.getSnapshot();
    const result = latest.result;
    if (result) {
      cancelReceiptMotion();
      markSavedTransaction(workspace.state.ledger!.id, result.id);
      withViewTransition(
        () => {
          if (scope.getSnapshot() !== owner) return;
          onSettled("accepted");
          onClose();
          router.push(`/transactions/${result.id}`);
        },
        historyCapture({ id: result.id, origin: reviewSurface(), destination: "surface" }),
      );
    } else {
      withViewTransition(
        () => {
          if (scope.getSnapshot() !== owner) return;
          onSettled("rejected");
          onClose();
        },
        receiptCapture({
          id: bundle.id ?? undefined,
          origin: reviewSurface(),
          destination: "remove",
          list: document.querySelector<HTMLElement>(".receipt-list"),
        }),
      );
    }
  }
  const file = detail?.files[Math.min(index, detail.files.length - 1)];
  return (
    <MagneticSheet
      className="receipt-review"
      open
      title={bundle.id ? "Review receipt" : "Review transaction"}
      onClose={close}
      fallbackFocus={document.getElementById(
        bundle.id ? "receipts-heading" : "new-transaction-heading",
      )}
    >
      <span
        hidden
        data-transition-ready={
          unavailable ||
          state.tag === "failed" ||
          (state.tag === "ready" &&
            (!!visibleDraft || workspace.state.refs.categories.tag === "failed"))
        }
      />
      <p className="sr-only" aria-live="polite">
        {busy ? announcement : ""}
      </p>
      {unavailable ? (
        <InlineNotice>This proposal is unavailable.</InlineNotice>
      ) : (
        <>
          {state.error && <InlineNotice tone="warn">{state.error}</InlineNotice>}
          {state.tag === "loading" && !state.draft && <p role="status">Loading proposal…</p>}
          {(state.tag === "failed" || state.action === "conflict") && (
            <Button
              disabled={cooling}
              onClick={() => {
                if (bundle.pending_proposal_id) {
                  void controller.open(bundle.id, bundle.pending_proposal_id);
                  if (bundle.id) void openBundle?.(bundle.id);
                }
              }}
            >
              Reload proposal status
            </Button>
          )}
          {state.proposal && (
            <div className={`proposal-comparison${bundle.id ? "" : " proposal-text"}`}>
              {bundle.id && (
                <section className="proposal-receipt" aria-label="Receipt preview">
                  {file && renderImage ? (
                    renderImage(file)
                  ) : (
                    <p>{detail ? "No files in this bundle." : "Loading files…"}</p>
                  )}
                  {detail && (
                    <div className="evidence-viewer-controls">
                      <Button
                        disabled={index === 0}
                        onClick={() => setIndex((i) => Math.max(0, i - 1))}
                      >
                        Previous image
                      </Button>
                      <span>
                        File {detail.files.length ? index + 1 : 0} of {detail.files.length}
                      </span>
                      <Button
                        disabled={index >= detail.files.length - 1}
                        onClick={() => setIndex((i) => i + 1)}
                      >
                        Next image
                      </Button>
                    </div>
                  )}
                  {detail?.next_file_order != null && (
                    <Button
                      disabled={evidence?.state.more}
                      onClick={() => {
                        if (bundle.id) void openBundle?.(bundle.id, true);
                      }}
                    >
                      Load more files
                    </Button>
                  )}
                </section>
              )}
              <section className="proposal-editor" aria-label="Review transaction proposal">
                {state.proposal.status !== "pending" && (
                  <InlineNotice>
                    This proposal is {state.proposal.status}.{" "}
                    <Link href="/transactions">View history</Link>
                  </InlineNotice>
                )}
                {!visibleDraft ? (
                  <InlineNotice>
                    {workspace.state.refs.categories.tag === "failed" ? (
                      <>
                        Couldn’t load categories.{" "}
                        <Button disabled={categoriesCooling} onClick={workspace.refreshCategories}>
                          Retry categories
                        </Button>
                      </>
                    ) : (
                      "Loading categories…"
                    )}
                  </InlineNotice>
                ) : (
                  <TransactionDraftForm
                    draft={visibleDraft}
                    refs={workspace.state.refs}
                    errors={state.errors}
                    disabled={disabled}
                    busy={busy}
                    label="Proposal review"
                    hints={proposalHints(state.proposal)}
                    getDraft={() => controller.getSnapshot().draft}
                    onChange={controller.updateDraft}
                    onSubmit={async () => {
                      await controller.accept(workspace.state.refs);
                      settled();
                    }}
                    onRetryCategories={workspace.refreshCategories}
                    onRetryMethods={workspace.refreshMethods}
                    afterAllocations={
                      <ItemsSection
                        items={state.proposal.candidate.items.map((item, item_order) => {
                          const confirmed = state.confirmedItems.find(
                            (row) => row.item_order === item_order,
                          );
                          return {
                            item_order,
                            raw_description: item.description,
                            display_name: item.display_name ?? null,
                            total_amount: item.total_amount ?? null,
                            category_id: confirmed
                              ? confirmed.category_id
                              : (item.category_id ?? null),
                            user_confirmed: !!confirmed,
                          };
                        })}
                        currency={visibleDraft.fields.currency}
                        categories={workspace.state.refs.categories}
                        disabled={disabled}
                        onChange={(item_order, category_id) =>
                          controller.confirmItems([{ item_order, category_id }])
                        }
                        onConfirmAll={() =>
                          controller.confirmItems(
                            state.proposal!.candidate.items.map(
                              (item, item_order) =>
                                state.confirmedItems.find(
                                  (row) => row.item_order === item_order,
                                ) ?? { item_order, category_id: item.category_id ?? null },
                            ),
                          )
                        }
                      />
                    }
                    footer={
                      <div className="proposal-actions glass">
                        <Button variant="primary" size="lg" type="submit" disabled={disabled}>
                          Accept
                        </Button>
                        <Button
                          variant="quiet"
                          size="lg"
                          disabled={disabled}
                          onClick={(event) => {
                            setTrigger(event.currentTarget);
                            setConfirmation("reject");
                          }}
                        >
                          Reject
                        </Button>
                      </div>
                    }
                  >
                    {state.readOnly && <InlineNotice>This ledger is read-only.</InlineNotice>}
                    {state.action === "uncertain" && (
                      <Button
                        disabled={cooling}
                        onClick={async () => {
                          await controller.retryAction();
                          settled();
                        }}
                      >
                        {state.submitted?.kind === "accept"
                          ? "Check acceptance"
                          : "Retry rejection"}
                      </Button>
                    )}
                  </TransactionDraftForm>
                )}
              </section>
            </div>
          )}
        </>
      )}
      {confirmation === "reject" && (
        <Dialog open title="Reject proposal?" onClose={() => setConfirmation(null)}>
          <p>
            {bundle.id ? "The receipt files will stay available." : "No transaction will be saved."}
          </p>
          <Button onClick={() => setConfirmation(null)}>Cancel</Button>
          <Button
            variant="quiet"
            onClick={async () => {
              setConfirmation(null);
              await controller.reject();
              settled();
            }}
          >
            Reject
          </Button>
        </Dialog>
      )}
      <ConfirmDialog
        open={confirmation === "discard"}
        intent="discard"
        returnFocus={trigger}
        onCancel={() => setConfirmation(null)}
        onConfirm={() => {
          setConfirmation(null);
          dismiss();
        }}
      />
    </MagneticSheet>
  );
}
