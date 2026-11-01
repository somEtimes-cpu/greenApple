"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { Button } from "../../components/ui/button";
import { Sheet } from "../../components/ui/dialog";
import { InlineNotice } from "../../components/ui/inline-notice";
import { NavigationLink } from "../../components/ui/navigation";
import { ApiFailure } from "../../lib/api";
import type { TransactionDetail } from "../transactions/contracts";
import { claimError, listClaims, putMember } from "./api";
import type { GroupDetail, GroupPage, GroupSummary } from "./contracts";
import { ClaimEditor } from "./editor";
import { ClaimFigures } from "./figures";
import { MemberAmountForm } from "./members";
import { ClaimScope, useClaims, useClaimWrite } from "./session";

export function AddToClaim({
  transaction,
  disabled,
}: {
  transaction: TransactionDetail;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [opened, setOpened] = useState(false);
  return (
    <>
      <Button
        variant="secondary"
        disabled={disabled}
        onClick={() => {
          setOpen(true);
          setOpened(true);
        }}
      >
        Add to claim
      </Button>
      {opened && (
        <ClaimScope>
          <ChooseClaim open={open} transaction={transaction} onClose={() => setOpen(false)} />
        </ClaimScope>
      )}
    </>
  );
}
function ChooseClaim({
  open,
  transaction,
  onClose,
}: {
  open: boolean;
  transaction: TransactionDetail;
  onClose: () => void;
}) {
  const { request, ledger, readOnly } = useClaims();
  const [page, setPage] = useState<GroupPage | null>(null);
  const [cursor, setCursor] = useState<string>();
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<GroupSummary | null>(null);
  const write = useClaimWrite(selected?.id ?? "create");
  const creationWrite = useClaimWrite("create");
  const [reviewing, setReviewing] = useState(false);
  const reviewed = useEffectEvent(() => {
    if (reviewing && write.uncertainTarget === "create") {
      creationWrite.reviewed();
      setReviewing(false);
    }
  });
  const [saved, setSaved] = useState<GroupDetail | null>(null);
  useEffect(() => {
    let current = true;
    void listClaims(request, ledger.id, "open", cursor)
      .then((value) => {
        if (current) {
          setPage(value);
          reviewed();
        }
      })
      .catch((failure: unknown) => {
        if (current && !(failure instanceof ApiFailure && failure.kind === "cancelled"))
          setError(claimError(failure));
      });
    return () => {
      current = false;
    };
  }, [request, ledger.id, cursor, revision]);
  function read(next?: string) {
    setPage(null);
    setError("");
    setSelected(null);
    setCursor(next);
    setRevision((value) => value + 1);
  }
  return (
    <Sheet
      open={open}
      title="Add to claim"
      onClose={() => {
        if (!write.busy) {
          if (saved) {
            setSaved(null);
            setSelected(null);
          }
          onClose();
        }
      }}
    >
      {saved ? (
        <>
          <p role="status">Added to {saved.name}.</p>
          <ClaimFigures group={saved} detailed />
          {"kind_warning" in saved && saved.kind_warning === true && (
            <p className="field-help">This payment is not recorded as reimbursement income.</p>
          )}
          <NavigationLink
            activePath={`/transactions/${transaction.id}`}
            href={`/reimbursements/${saved.id}`}
            onClick={onClose}
          >
            View claim
          </NavigationLink>
        </>
      ) : (
        <>
          <p>
            {transaction.direction === "outflow" ? "Reimbursable expense" : "Reimbursement payment"}
          </p>
          {error ? (
            <InlineNotice tone="error">
              {error}
              <Button variant="quiet" onClick={() => read(cursor)}>
                Retry
              </Button>
            </InlineNotice>
          ) : !page ? (
            <p role="status">Loading open claims…</p>
          ) : (
            <>
              <ul className="claim-picker-list">
                {page.items
                  .filter((group) => group.currency === transaction.currency)
                  .map((group) => (
                    <li key={group.id}>
                      <Button
                        variant="quiet"
                        disabled={write.disabled}
                        aria-pressed={selected?.id === group.id}
                        onClick={() => setSelected(group)}
                      >
                        {group.name}
                      </Button>
                    </li>
                  ))}
              </ul>
              {!page.items.some((group) => group.currency === transaction.currency) && (
                <p>No open {transaction.currency} claims on this page.</p>
              )}
              <div className="claim-actions">
                {cursor && (
                  <Button variant="quiet" disabled={write.disabled} onClick={() => read()}>
                    First open claims
                  </Button>
                )}
                {page.next_cursor && (
                  <Button
                    variant="secondary"
                    disabled={write.disabled}
                    onClick={() => read(page.next_cursor!)}
                  >
                    Next open claims
                  </Button>
                )}
              </div>
            </>
          )}
          {!readOnly && (
            <Button variant="secondary" disabled={write.disabled} onClick={() => setCreating(true)}>
              New claim
            </Button>
          )}
          {selected && (
            <section aria-label="Selected claim">
              <h3>{selected.name}</h3>
              {selected.currency !== transaction.currency ? (
                <p role="alert">Choose a claim in {transaction.currency}.</p>
              ) : (
                <MemberAmountForm
                  key={selected.id}
                  kind={transaction.direction === "outflow" ? "expenses" : "payments"}
                  currency={transaction.currency}
                  initialAmount={transaction.amount}
                  disabled={write.disabled}
                  onSave={(input) =>
                    void write.run(
                      () =>
                        putMember(
                          request,
                          ledger.id,
                          selected.id,
                          transaction.direction === "outflow" ? "expenses" : "payments",
                          transaction.id,
                          input,
                        ),
                      setSaved,
                    )
                  }
                />
              )}
            </section>
          )}
          {write.error && <InlineNotice tone="error">{write.error}</InlineNotice>}
          {write.uncertainTarget === "create" && (
            <Button
              variant="secondary"
              onClick={() => {
                read();
                setReviewing(true);
              }}
            >
              Review saved claims
            </Button>
          )}
          {write.uncertainTarget && write.uncertainTarget !== "create" && (
            <NavigationLink
              activePath={`/transactions/${transaction.id}`}
              href={`/reimbursements/${write.uncertainTarget}`}
              onClick={onClose}
            >
              Review saved claim
            </NavigationLink>
          )}
          {creating && (
            <ClaimEditor
              onClose={() => setCreating(false)}
              onSaved={(group) => {
                setSelected(group);
                setCreating(false);
              }}
            />
          )}
        </>
      )}
    </Sheet>
  );
}
