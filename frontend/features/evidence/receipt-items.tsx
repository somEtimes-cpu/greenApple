"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "../../app/auth-provider";
import { Money } from "../../components/ui/money";
import { useWorkspaceScope } from "../transactions/workspace";
import { getEvidenceItems } from "./api";
import type { EvidenceBundle, EvidenceItems } from "./contracts";

/** Exact decimal text without trailing fractional zeros: "2.0000" → "2". */
function plainDecimal(value: string) {
  return value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value;
}

/** The receipt's items: the saved transaction's once saved, otherwise as read. */
export function ReceiptItems({ bundle }: { bundle: Pick<EvidenceBundle, "id" | "status"> }) {
  const { request } = useAuth();
  const scope = useWorkspaceScope();
  // A status change (read → saved, or a new read) can change which items apply.
  const key = `${bundle.id}:${bundle.status}`;
  const [result, setResult] = useState<{ key: string; data: EvidenceItems | null } | null>(null);
  useEffect(() => {
    const owner = scope.getSnapshot();
    if (owner.tag !== "ready") return;
    const attempt = new AbortController();
    getEvidenceItems(request, owner.ledgerId, bundle.id, attempt.signal).then(
      (data) => {
        if (!attempt.signal.aborted) setResult({ key, data });
      },
      () => {
        if (!attempt.signal.aborted) setResult({ key, data: null });
      },
    );
    return () => attempt.abort();
  }, [request, scope, bundle.id, key]);

  if (result?.key !== key) return <p role="status">Loading items…</p>;
  if (!result.data) return <p className="text-ink-muted">Couldn’t load the items.</p>;
  const { source, transaction_id, currency, items } = result.data;
  if (source === "none") return null;
  return (
    <section className="receipt-items" aria-labelledby={`receipt-items-${bundle.id}`}>
      <div className="section-heading">
        <h3 id={`receipt-items-${bundle.id}`}>Items</h3>
        {transaction_id && <Link href={`/transactions/${transaction_id}`}>View transaction</Link>}
      </div>
      {source === "read" && <p className="text-ink-muted">Read from the receipt. Not saved yet.</p>}
      {items.length === 0 ? (
        <p className="text-ink-muted">
          {source === "saved" ? "No items saved." : "No items found on this receipt."}
        </p>
      ) : (
        <ul className="item-list" aria-label="Receipt items">
          {items.map((item, index) => (
            <li key={index}>
              <div className="item-description">
                <span>{item.description}</span>
                {item.total_amount === null ? (
                  <span className="text-ink-muted">Amount unknown</span>
                ) : currency ? (
                  <Money amount={item.total_amount} currency={currency} />
                ) : (
                  <span>{item.total_amount}</span>
                )}
              </div>
              {(item.quantity !== null || source === "saved") && (
                <p className="receipt-item-meta text-ink-muted">
                  {item.quantity !== null && <span>Qty {plainDecimal(item.quantity)}</span>}
                  {source === "saved" && <span>{item.category_name ?? "Unclassified"}</span>}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
