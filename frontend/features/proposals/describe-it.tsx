"use client";
import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { useAuth } from "../../app/auth-provider";
import { Button } from "../../components/ui/button";
import { Field, Textarea } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { useReadCooldown, useWorkspaceScope } from "../transactions/workspace";
import { withViewTransition } from "../../lib/navigation-transition";
import { receiptCapture } from "../evidence/receipt-motion";
import { ProposalReview } from "./proposal-review";
import { createTextEntryController, emptyTextEntry } from "./text-entry-controller";

export function DescribeIt({ labelledBy }: { labelledBy?: string }) {
  const composer = useRef<HTMLFormElement>(null);
  const [presented, setPresented] = useState<string | null>(null);
  const auth = useAuth();
  const scope = useWorkspaceScope();
  const [controller] = useState(() => createTextEntryController(auth, scope));
  const state = useSyncExternalStore(
    controller.subscribe,
    controller.getSnapshot,
    () => emptyTextEntry,
  );
  const cooling = useReadCooldown(state.retryAt);
  useLayoutEffect(() => controller.connect(), [controller]);
  if (!state.writable) return null;
  return (
    <>
      <form
        ref={composer}
        className="describe-entry"
        aria-label="Describe a transaction"
        onSubmit={(event) => {
          event.preventDefault();
          void controller.submit().then(() => {
            const proposal = controller.getSnapshot().proposal;
            if (!proposal || !composer.current?.isConnected) return;
            withViewTransition(
              () => setPresented(proposal.id),
              receiptCapture({
                origin: composer.current,
                destination: "review",
              }),
            );
          });
        }}
      >
        <Field
          label={labelledBy ? undefined : "Quick add"}
          hint="Write it the way you’d say it. You’ll check the draft before anything is saved."
        >
          <Textarea
            aria-label={labelledBy ? undefined : "Quick add"}
            aria-labelledby={labelledBy}
            rows={2}
            maxLength={4000}
            required
            disabled={state.busy || !!state.proposal}
            value={state.text}
            onChange={(event) => controller.updateText(event.target.value)}
            placeholder="paid 18 cash for lunch at Panera yesterday"
          />
        </Field>
        {state.error && <InlineNotice tone="warn">{state.error}</InlineNotice>}
        <Button type="submit" disabled={state.busy || cooling || !!state.proposal}>
          {state.busy
            ? "Making a draft…"
            : cooling
              ? "Please wait before retrying"
              : "Make a draft"}
        </Button>
        <span role="status" className="sr-only">
          {state.busy ? "Creating a draft for review." : ""}
        </span>
      </form>
      {state.proposal && state.proposal.id === presented && (
        <ProposalReview
          proposal={state.proposal}
          onClose={controller.closeReview}
          onSettled={controller.settled}
        />
      )}
    </>
  );
}
