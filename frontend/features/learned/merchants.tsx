"use client";

import { useCallback, useState } from "react";
import { ShareBarList } from "../../components/ui/bar-list";
import { Button } from "../../components/ui/button";
import { EmptyState } from "../../components/ui/empty-state";
import { Field, Input } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { getProfile, listMerchants } from "./api";
import { PageControls } from "./controls";
import { usePageData } from "./page-data";
import { useLearned } from "./session";

export function Merchants() {
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  return (
    <section className="learned-section" aria-labelledby="merchants-title">
      <div className="learned-heading">
        <div>
          <h2 id="merchants-title">Merchant summaries</h2>
          <p>Your most frequent categories, with recent transactions carrying more weight.</p>
        </div>
      </div>
      <form
        className="learned-search"
        onSubmit={(event) => {
          event.preventDefault();
          setQuery(search.trim());
        }}
      >
        <Field label="Find a merchant">
          <Input
            type="search"
            value={search}
            maxLength={255}
            onChange={(event) => setSearch(event.target.value)}
          />
        </Field>
        <Button type="submit">Search merchants</Button>
      </form>
      <MerchantList key={query} query={query} />
    </section>
  );
}
function MerchantList({ query }: { query: string }) {
  const { request, ledger } = useLearned();
  const load = useCallback(
    (cursor?: string, signal?: AbortSignal) =>
      listMerchants(request, ledger.id, query, cursor, signal),
    [request, ledger.id, query],
  );
  const page = usePageData(load);
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <>
      {page.error ? (
        <InlineNotice tone="error">{page.error}</InlineNotice>
      ) : !page.data ? (
        <p role="status">Loading merchants…</p>
      ) : !page.data.items.length ? (
        <EmptyState action={null}>No merchants found.</EmptyState>
      ) : (
        <ul className="learned-summaries">
          {page.data.items.map((merchant) => (
            <li key={merchant.id}>
              <Button
                variant="quiet"
                className="learned-summary-toggle"
                aria-expanded={selected === merchant.id}
                aria-controls={`profile-${merchant.id}`}
                onClick={() => setSelected(selected === merchant.id ? null : merchant.id)}
              >
                <span>{merchant.name}</span>
                <span className="field-help">
                  {merchant.transaction_count}{" "}
                  {merchant.transaction_count === 1 ? "transaction" : "transactions"}
                </span>
              </Button>
              <div id={`profile-${merchant.id}`}>
                {selected === merchant.id && <MerchantProfile id={merchant.id} />}
              </div>
            </li>
          ))}
        </ul>
      )}
      <PageControls
        label="merchants"
        cursor={page.cursor}
        next={page.data?.next_cursor}
        read={(cursor) => {
          setSelected(null);
          page.read(cursor);
        }}
      />
    </>
  );
}
function MerchantProfile({ id }: { id: string }) {
  const { request, ledger } = useLearned();
  const load = useCallback(
    (_cursor?: string, signal?: AbortSignal) => getProfile(request, ledger.id, id, signal),
    [request, ledger.id, id],
  );
  const profile = usePageData(load);
  return (
    <div className="learned-profile">
      {profile.error ? (
        <InlineNotice tone="error">
          {profile.error}{" "}
          <Button variant="quiet" onClick={() => profile.read()}>
            Retry summary
          </Button>
        </InlineNotice>
      ) : !profile.data ? (
        <p role="status">Loading category summary…</p>
      ) : profile.data.categories.length ? (
        <>
          <ShareBarList
            label={`${profile.data.merchant_name} top categories`}
            items={profile.data.categories.slice(0, 5).map((item) => ({
              id: item.category_id,
              label: item.category_name,
              share: item.share,
              detail: `${item.transaction_count} ${item.transaction_count === 1 ? "transaction" : "transactions"}`,
            }))}
          />
          <p className="field-help">
            As of {profile.data.as_of}. Shares reflect category frequency, not spending amounts.
          </p>
        </>
      ) : (
        <EmptyState action={null}>No categorized transactions yet.</EmptyState>
      )}
    </div>
  );
}
