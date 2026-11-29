"use client";

import { useState } from "react";
import { Button } from "../../components/ui/button";
import { Sheet } from "../../components/ui/dialog";
import { CurrencySelect } from "../../components/ui/currency-select";
import { Field, Input, Textarea } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { saveClaim } from "./api";
import { GroupInputSchema, isEmpty, type GroupDetail } from "./contracts";
import { useClaims, useClaimWrite } from "./session";

export function ClaimEditor({
  group,
  onSaved,
  onClose,
}: {
  group?: GroupDetail;
  onSaved: (group: GroupDetail) => void;
  onClose: () => void;
}) {
  const { request, ledger } = useClaims();
  const write = useClaimWrite(group?.id ?? "create");
  const [draft, setDraft] = useState({
    name: group?.name ?? "",
    description: group?.description ?? "",
    start_date: group?.start_date ?? "",
    end_date: group?.end_date ?? "",
    currency: group?.currency ?? ledger.base_currency,
  });
  const [invalid, setInvalid] = useState(false);
  const currencyEditable = !group || (group.status === "open" && isEmpty(group));
  const title = group ? "Edit claim" : "New claim";
  return (
    <Sheet
      open
      title={title}
      onClose={() => {
        if (!write.busy) onClose();
      }}
    >
      <form
        className="claim-form"
        aria-label={title}
        onSubmit={(event) => {
          event.preventDefault();
          const input = GroupInputSchema.safeParse({
            ...draft,
            description: draft.description.trim() || null,
            start_date: draft.start_date || null,
            end_date: draft.end_date || null,
          });
          setInvalid(!input.success);
          if (input.success)
            void write.run(() => saveClaim(request, ledger.id, input.data, group?.id), onSaved);
        }}
      >
        <fieldset disabled={write.disabled}>
          <Field label="Name" required>
            <Input
              value={draft.name}
              maxLength={255}
              onChange={(event) => setDraft({ ...draft, name: event.target.value })}
            />
          </Field>
          <Field label="Description">
            <Textarea
              value={draft.description}
              maxLength={4000}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })}
            />
          </Field>
          <div className="claim-columns">
            {(["start_date", "end_date"] as const).map((field) => (
              <Field key={field} label={field === "start_date" ? "Start date" : "End date"}>
                <Input
                  type="date"
                  min="0001-01-01"
                  max="9999-12-31"
                  value={draft[field]}
                  onChange={(event) => setDraft({ ...draft, [field]: event.target.value })}
                />
              </Field>
            ))}
          </div>
          <Field
            label="Currency"
            required
            hint={
              currencyEditable ? undefined : "Currency can only change on an open, empty claim."
            }
          >
            <CurrencySelect
              value={draft.currency}
              preferred={ledger.base_currency}
              disabled={!currencyEditable}
              onChange={(event) => setDraft({ ...draft, currency: event.target.value })}
            />
          </Field>
          <Button type="submit" variant="primary">
            {group ? "Save claim" : "Create claim"}
          </Button>
        </fieldset>
        {invalid && (
          <InlineNotice tone="error">
            Add a name, a currency, and an end date that isn’t before the start date.
          </InlineNotice>
        )}
        {write.error && <InlineNotice tone="error">{write.error}</InlineNotice>}
        {write.uncertain && <p>Close this form and check your saved claims before trying again.</p>}
        {write.busy && <p role="status">Saving claim…</p>}
      </form>
    </Sheet>
  );
}
