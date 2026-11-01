"use client";

import { useCallback, useState } from "react";
import { Button } from "../../components/ui/button";
import { EmptyState } from "../../components/ui/empty-state";
import { InlineNotice } from "../../components/ui/inline-notice";
import { withViewTransition } from "../../lib/navigation-transition";
import { deleteLearned, listMappings } from "./api";
import type { Mapping } from "./contracts";
import { DeleteConfirmation, PageControls } from "./controls";
import { usePageData } from "./page-data";
import { useLearned, useLearnedWrite } from "./session";

export function Mappings() {
  const { request, ledger, readOnly } = useLearned();
  const write = useLearnedWrite();
  const load = useCallback(
    (cursor?: string, signal?: AbortSignal) =>
      listMappings(request, ledger.id, cursor, undefined, signal),
    [request, ledger.id],
  );
  const page = usePageData(load, write.reviewed);
  const [removing, setRemoving] = useState<Mapping | null>(null);
  const [notice, setNotice] = useState("");
  const [heading, setHeading] = useState<HTMLHeadingElement | null>(null);
  const groups = new Map<string, Mapping[]>();
  for (const item of page.data?.items ?? [])
    groups.set(item.merchant_id, [...(groups.get(item.merchant_id) ?? []), item]);
  return (
    <section className="learned-section" aria-labelledby="mappings-title">
      <div className="learned-heading">
        <div>
          <h2 id="mappings-title" ref={setHeading} tabIndex={-1}>
            Item mappings
          </h2>
          <p>Receipt descriptions linked to categories through your confirmations.</p>
        </div>
      </div>
      {notice && <p role="status">{notice}</p>}
      {write.error && !removing && <InlineNotice tone="error">{write.error}</InlineNotice>}
      {write.needsReview && (
        <InlineNotice>
          Close the dialog and refresh mappings to review the saved entries.
        </InlineNotice>
      )}
      {page.error ? (
        <InlineNotice tone="error">{page.error}</InlineNotice>
      ) : !page.data ? (
        <p role="status">Loading item mappings…</p>
      ) : !page.data.items.length ? (
        <EmptyState action={null}>
          No item mappings yet. Confirm receipt items to teach their categories.
        </EmptyState>
      ) : (
        Array.from(groups, ([id, items]) => (
          <div className="learned-merchant-group" key={id}>
            <h3>{items[0].merchant_name}</h3>
            <ul className="learned-list">
              {items.map((item) => (
                <li key={item.id}>
                  <div className="learned-row-text">
                    <p>
                      <strong>{item.descriptor_example}</strong> <span aria-hidden="true">→</span>{" "}
                      {item.category_name ?? "Unknown category"}
                    </p>
                    <dl className="learned-metadata">
                      <div>
                        <dt>Observations</dt>
                        <dd>{item.observation_count}</dd>
                      </div>
                      <div>
                        <dt>Corrections</dt>
                        <dd>{item.correction_count}</dd>
                      </div>
                      <div>
                        <dt>Confidence</dt>
                        <dd>{item.confidence}</dd>
                      </div>
                      <div>
                        <dt>Last seen</dt>
                        <dd>
                          {new Intl.DateTimeFormat(undefined, {
                            timeZone: ledger.timezone,
                            dateStyle: "medium",
                          }).format(new Date(item.last_seen_at))}
                        </dd>
                      </div>
                    </dl>
                  </div>
                  {!readOnly && (
                    <Button
                      variant="quiet"
                      disabled={write.disabled}
                      aria-label={`Delete mapping for ${item.descriptor_example} at ${item.merchant_name}`}
                      onClick={() => setRemoving(item)}
                    >
                      Delete
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))
      )}
      <PageControls
        label="mappings"
        cursor={page.cursor}
        next={page.data?.next_cursor}
        disabled={write.busy}
        read={page.read}
      />
      {removing && (
        <DeleteConfirmation
          kind="mapping"
          name={`${removing.descriptor_example} at ${removing.merchant_name}`}
          busy={write.busy}
          disabled={write.disabled}
          error={write.error}
          fallbackFocus={heading}
          onClose={() => setRemoving(null)}
          onConfirm={() =>
            void write.run(
              () => deleteLearned(request, ledger.id, "mapping", removing.id),
              () => {
                withViewTransition(() => {
                  setRemoving(null);
                  setNotice("Mapping deleted. Past transactions are not changed.");
                  page.read();
                });
              },
            )
          }
        />
      )}
    </section>
  );
}
