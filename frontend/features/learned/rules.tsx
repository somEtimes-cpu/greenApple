"use client";

import { useCallback, useRef, useState } from "react";
import { Button } from "../../components/ui/button";
import { Chip } from "../../components/ui/chip";
import { Dialog } from "../../components/ui/dialog";
import { EmptyState } from "../../components/ui/empty-state";
import { Field, Input, Select } from "../../components/ui/field";
import { InlineNotice } from "../../components/ui/inline-notice";
import { withViewTransition } from "../../lib/navigation-transition";
import { listCategories } from "../transactions/api";
import type { CategoryList } from "../transactions/contracts";
import { deleteLearned, listRules, saveRule } from "./api";
import { RuleInputSchema, type Rule, type RuleInput } from "./contracts";
import { DeleteConfirmation, PageControls } from "./controls";
import { usePageData } from "./page-data";
import { useLearned, useLearnedWrite } from "./session";

export function Rules() {
  const { request, ledger, readOnly } = useLearned();
  const write = useLearnedWrite();
  const load = useCallback(
    async (cursor?: string, signal?: AbortSignal) => {
      const [page, categories] = await Promise.all([
        listRules(request, ledger.id, cursor, signal),
        listCategories(request, ledger.id, signal),
      ]);
      return { ...page, categories: categories.categories };
    },
    [request, ledger.id],
  );
  const page = usePageData(load, write.reviewed);
  const [editing, setEditing] = useState<Rule | "new" | null>(null);
  const [removing, setRemoving] = useState<Rule | null>(null);
  const [notice, setNotice] = useState("");
  const [heading, setHeading] = useState<HTMLHeadingElement | null>(null);
  function saved(message: string) {
    withViewTransition(() => {
      setEditing(null);
      setRemoving(null);
      setNotice(message);
      page.read();
    });
  }
  return (
    <section className="learned-section" aria-labelledby="rules-title">
      <div className="learned-heading">
        <div>
          <h2 id="rules-title" ref={setHeading} tabIndex={-1}>
            Rules
          </h2>
          <p>Categories you’ve picked for things you buy often, like skincare.</p>
        </div>
        {!readOnly && (
          <Button
            variant="primary"
            disabled={write.disabled || !page.data}
            onClick={() => setEditing("new")}
          >
            Add rule
          </Button>
        )}
      </div>
      {notice && <p role="status">{notice}</p>}
      {write.error && !editing && !removing && (
        <InlineNotice tone="error">{write.error}</InlineNotice>
      )}
      {write.needsReview && (
        <InlineNotice>Close this and refresh the rules to see what was saved.</InlineNotice>
      )}
      {page.error ? (
        <InlineNotice tone="error">{page.error}</InlineNotice>
      ) : !page.data ? (
        <p role="status">Loading rules…</p>
      ) : (
        <>
          {!page.data.preferences.length ? (
            <EmptyState action={null}>
              No rules yet. Add something you buy and the category it belongs in.
            </EmptyState>
          ) : (
            <ul className="learned-list">
              {page.data.preferences.map((rule) => (
                <li key={rule.id}>
                  <div className="learned-row-text">
                    <p>
                      <strong>{rule.concept_key}</strong> <span aria-hidden="true">→</span>{" "}
                      {page.data!.categories.find(
                        (category) => category.id === rule.preferred_category_id,
                      )?.name ?? "Unavailable category"}
                    </p>
                    <Chip tone={rule.source === "user" ? "leaf" : "neutral"}>
                      {rule.source === "user" ? "User" : "Learned"}
                    </Chip>
                  </div>
                  {!readOnly && (
                    <div className="learned-actions">
                      {rule.source === "user" && (
                        <Button
                          variant="quiet"
                          disabled={write.disabled}
                          aria-label={`Edit category for ${rule.concept_key}`}
                          onClick={() => setEditing(rule)}
                        >
                          Edit category
                        </Button>
                      )}
                      <Button
                        variant="quiet"
                        disabled={write.disabled}
                        aria-label={`Delete rule for ${rule.concept_key}`}
                        onClick={() => setRemoving(rule)}
                      >
                        Delete
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      <PageControls
        label="rules"
        cursor={page.cursor}
        next={page.data?.next_after}
        disabled={write.busy}
        read={page.read}
      />
      {editing && page.data && (
        <RuleEditor
          fallbackFocus={heading}
          rule={editing === "new" ? null : editing}
          categories={page.data.categories}
          busy={write.busy}
          disabled={write.disabled}
          error={write.error}
          onClose={() => {
            if (!write.busy) setEditing(null);
          }}
          onSave={(input) =>
            void write.run(
              () => saveRule(request, ledger.id, input, editing === "new" ? undefined : editing.id),
              () => saved("Rule saved."),
            )
          }
        />
      )}
      {removing && (
        <DeleteConfirmation
          kind="rule"
          name={removing.concept_key}
          busy={write.busy}
          disabled={write.disabled}
          error={write.error}
          fallbackFocus={heading}
          onClose={() => setRemoving(null)}
          onConfirm={() =>
            void write.run(
              () => deleteLearned(request, ledger.id, "rule", removing.id),
              () => saved("Rule deleted. Past transactions stay as they are."),
            )
          }
        />
      )}
    </section>
  );
}
function RuleEditor({
  fallbackFocus,
  rule,
  categories,
  busy,
  disabled,
  error,
  onClose,
  onSave,
}: {
  fallbackFocus: HTMLElement | null;
  rule: Rule | null;
  categories: CategoryList["categories"];
  busy: boolean;
  disabled: boolean;
  error: string;
  onClose: () => void;
  onSave: (input: RuleInput) => void;
}) {
  const eligible = categories.filter(
    (category) => category.is_active && category.direction_scope !== "inflow",
  );
  const [concept, setConcept] = useState(rule?.concept_key ?? "");
  const [category, setCategory] = useState(
    eligible.some((item) => item.id === rule?.preferred_category_id)
      ? rule!.preferred_category_id
      : "",
  );
  const [invalid, setInvalid] = useState(false);
  const conceptControl = useRef<HTMLInputElement>(null);
  const categoryControl = useRef<HTMLSelectElement>(null);
  return (
    <Dialog
      open
      title={rule ? "Edit category" : "Add rule"}
      onClose={onClose}
      fallbackFocus={fallbackFocus}
    >
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          const parsed = RuleInputSchema.safeParse({
            concept_key: concept,
            preferred_category_id: category,
          });
          if (!parsed.success) {
            setInvalid(true);
            if (parsed.error.issues.some((issue) => issue.path[0] === "concept_key"))
              conceptControl.current?.focus();
            else categoryControl.current?.focus();
            return;
          }
          onSave(parsed.data);
        }}
      >
        {error && <InlineNotice tone="error">{error}</InlineNotice>}
        <Field
          label="Concept"
          required
          hint="For example, skincare."
          error={
            invalid && !RuleInputSchema.shape.concept_key.safeParse(concept).success
              ? "Enter up to 64 characters."
              : undefined
          }
        >
          <Input
            ref={conceptControl}
            value={concept}
            maxLength={64}
            readOnly={!!rule}
            disabled={busy}
            onChange={(event) => {
              setConcept(event.target.value);
              setInvalid(false);
            }}
          />
        </Field>
        <Field
          label="Category"
          required
          error={invalid && !category ? "Choose a category." : undefined}
        >
          <Select
            ref={categoryControl}
            value={category}
            disabled={busy}
            onChange={(event) => {
              setCategory(event.target.value);
              setInvalid(false);
            }}
          >
            <option value="">Choose a category</option>
            {eligible.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </Select>
        </Field>
        <div className="learned-actions">
          <Button disabled={busy} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" disabled={disabled}>
            {busy ? "Saving…" : "Save rule"}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
