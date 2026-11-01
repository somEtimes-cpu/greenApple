"use client";

import { useEffect, useEffectEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { Button } from "../../components/ui/button";
import { Chip } from "../../components/ui/chip";
import { EmptyState } from "../../components/ui/empty-state";
import { Field, Select } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { NavigationLink } from "../../components/ui/navigation";
import { useNavigationTransition } from "../../lib/navigation-transition";
import { ApiFailure } from "../../lib/api";
import { listClaims, claimError } from "./api";
import {
  activeStatuses,
  GroupStatusSchema,
  statusLabel,
  type GroupStatus,
  type GroupPage,
} from "./contracts";
import { ClaimEditor } from "./editor";
import { ClaimFigures } from "./figures";
import { useClaims, useClaimWrite } from "./session";

export function ClaimsList() {
  const [filter, setFilter] = useState<GroupStatus | "active">("active");
  const [creating, setCreating] = useState(false);
  const [revision, setRevision] = useState(0);
  const [reviewing, setReviewing] = useState(false);
  const write = useClaimWrite();
  const { readOnly } = useClaims();
  const navigate = useNavigationTransition();
  const router = useRouter();
  return (
    <section className="claims-view" aria-label="Claims">
      <div className="page-title claim-heading">
        <h1>Claims</h1>
        {!readOnly && (
          <Button variant="primary" disabled={write.disabled} onClick={() => setCreating(true)}>
            New claim
          </Button>
        )}
      </div>
      <Field label="Status">
        <Select value={filter} onChange={(event) => setFilter(event.target.value as typeof filter)}>
          <option value="active">Active claims</option>
          {GroupStatusSchema.options.map((status) => (
            <option key={status} value={status}>
              {statusLabel(status)}
            </option>
          ))}
        </Select>
      </Field>
      {write.error && <InlineNotice tone="error">{write.error}</InlineNotice>}
      {write.uncertainTarget === "create" && (
        <Button
          variant="secondary"
          disabled={write.busy}
          onClick={() => {
            setFilter("open");
            setRevision((value) => value + 1);
            setReviewing(true);
          }}
        >
          Review saved claims
        </Button>
      )}
      {write.uncertainTarget && write.uncertainTarget !== "create" && (
        <NavigationLink
          activePath="/reimbursements"
          href={`/reimbursements/${write.uncertainTarget}`}
        >
          Review the affected claim
        </NavigationLink>
      )}
      {(filter === "active" ? activeStatuses : [filter]).map((status) => (
        <ClaimStatusList
          key={`${status}/${revision}`}
          status={status}
          onNew={() => setCreating(true)}
          onRead={
            reviewing
              ? () => {
                  write.reviewed();
                  setReviewing(false);
                }
              : undefined
          }
        />
      ))}
      {creating && (
        <ClaimEditor
          onClose={() => setCreating(false)}
          onSaved={(group) => {
            const href = `/reimbursements/${group.id}`;
            if (navigate) navigate(href, "forward");
            else router.push(href);
          }}
        />
      )}
    </section>
  );
}
function ClaimStatusList({
  status,
  onNew,
  onRead,
}: {
  status: GroupStatus;
  onNew: () => void;
  onRead?: () => void;
}) {
  const { request, ledger, readOnly } = useClaims();
  const loaded = useEffectEvent(() => onRead?.());
  const write = useClaimWrite();
  const [cursor, setCursor] = useState<string>();
  const [page, setPage] = useState<GroupPage | null>(null);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let current = true;
    void listClaims(request, ledger.id, status, cursor)
      .then((value) => {
        if (current) {
          setPage(value);
          loaded();
        }
      })
      .catch((failure: unknown) => {
        if (current && !(failure instanceof ApiFailure && failure.kind === "cancelled"))
          setError(claimError(failure));
      });
    return () => {
      current = false;
    };
  }, [request, ledger.id, status, cursor, revision]);
  function read(next?: string) {
    setPage(null);
    setError("");
    setCursor(next);
    setRevision((value) => value + 1);
  }
  return (
    <section className="claim-status-list" aria-label={`${statusLabel(status)} claims`}>
      <h2>{statusLabel(status)}</h2>
      {error ? (
        <InlineNotice tone="error">
          {error}{" "}
          <Button variant="quiet" onClick={() => read(cursor)}>
            Retry
          </Button>
        </InlineNotice>
      ) : !page ? (
        <p role="status">Loading claims…</p>
      ) : (
        <>
          {!page.items.length ? (
            <EmptyState
              action={
                !readOnly && status === "open" ? (
                  <Button variant="secondary" disabled={write.disabled} onClick={onNew}>
                    New claim
                  </Button>
                ) : null
              }
            >
              No {statusLabel(status).toLowerCase()} claims.
            </EmptyState>
          ) : (
            <ul className="claim-list">
              {page.items.map((group) => (
                <li key={group.id}>
                  <div className="claim-heading">
                    <NavigationLink
                      activePath="/reimbursements"
                      href={`/reimbursements/${group.id}`}
                    >
                      {group.name}
                    </NavigationLink>
                    <Chip>{statusLabel(group.status)}</Chip>
                  </div>
                  <ClaimFigures group={group} />
                </li>
              ))}
            </ul>
          )}
          <div className="claim-actions">
            {cursor && (
              <Button variant="quiet" onClick={() => read()}>
                First {statusLabel(status).toLowerCase()} claims
              </Button>
            )}
            {page.next_cursor && (
              <Button variant="secondary" onClick={() => read(page.next_cursor!)}>
                Next {statusLabel(status).toLowerCase()} claims
              </Button>
            )}
          </div>
        </>
      )}
    </section>
  );
}
