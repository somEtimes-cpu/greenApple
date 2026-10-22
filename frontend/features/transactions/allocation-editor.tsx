"use client";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { allocationBalance, formatMoneyUnits, parseDraftMoney, parseWireMoney } from "./money";
import type { Draft, LoadState } from "./draft";
import { fallbackCategory, type Category } from "./references";
import { CategorySelector } from "./reference-selectors";
import { ConfirmDialog } from "./confirm-dialog";
import { useReadCooldown } from "./workspace";
import { Button } from "../../components/ui/button";
import { Field } from "../../components/ui/field";
import { MoneyInput } from "../../components/ui/money-input";
import { formatMoney } from "../../components/ui/format-money";
import { Icon } from "../../components/icon";
import { Chip } from "../../components/ui/chip";

export function describeBalance(draft: Draft): string {
  const balance = allocationBalance(
    draft.fields.amount,
    draft.rows.map((row) => row.amount),
  );
  if (balance.tag === "incomplete")
    return "Complete the allocation amounts to calculate the balance.";
  if (balance.tag === "balanced") return "Balanced";
  const money = (amount: string) =>
    /^[A-Z]{3}$/.test(draft.fields.currency) ? formatMoney(amount, draft.fields.currency) : amount;
  const total = parseDraftMoney(draft.fields.amount);
  return `Allocated ${money(balance.allocated)} of ${money(total.tag === "valid" ? total.canonical : draft.fields.amount)} · ${money(balance.difference)} ${balance.tag === "remaining" ? "left" : "over"}`;
}
export function AllocationEditor({
  draft,
  categories,
  onChange,
  onRetry,
  announcement,
  onAnnounce,
  disabled = false,
  error = false,
  hint,
}: {
  draft: Draft;
  categories: LoadState<Category[]>;
  onChange: (draft: Draft) => void;
  onRetry: () => void;
  announcement: string;
  onAnnounce: (draft: Draft) => void;
  disabled?: boolean;
  error?: boolean;
  hint?: ReactNode;
}) {
  const id = useId();
  const cooling = useReadCooldown(categories.tag === "failed" ? categories.retryAt : 0);
  const pendingFocus = useRef<string | null>(null);
  const [confirmation, setConfirmation] = useState<"zero" | "single" | null>(null);
  const [trigger, setTrigger] = useState<HTMLElement | null>(null);
  const focusId = (key: string) => `${id}-${key}-category`;
  useLayoutEffect(() => {
    if (pendingFocus.current) {
      document.getElementById(pendingFocus.current)?.focus();
      pendingFocus.current = null;
    }
  }, [draft.rows]);
  const fallback = categories.tag === "ready" ? fallbackCategory(categories.data) : null;
  const total = parseDraftMoney(draft.fields.amount);
  const balance = allocationBalance(
    draft.fields.amount,
    draft.rows.map((row) => row.amount),
  );
  function change(next: Draft, announce = false) {
    onChange(next);
    if (announce) onAnnounce(next);
  }
  function assignFallback(full: boolean) {
    if (!fallback || total.tag !== "valid" || total.units === BigInt("0")) return;
    if (full) {
      change(
        {
          ...draft,
          rows: [
            {
              key: draft.rows[0]?.key ?? crypto.randomUUID(),
              category_id: fallback.id,
              amount: total.canonical,
            },
          ],
        },
        true,
      );
      return;
    }
    if (balance.tag !== "remaining") return;
    const existing = draft.rows.find((row) => row.category_id === fallback.id);
    if (!existing && draft.rows.length >= 100) return;
    const increment = parseWireMoney(balance.difference)!;
    const original = existing ? parseDraftMoney(existing.amount) : null;
    if (existing && original?.tag !== "valid") return;
    const updated = formatMoneyUnits(
      (original?.tag === "valid" ? original.units : BigInt("0")) + increment,
    );
    const rows = existing
      ? draft.rows.map((row) => (row === existing ? { ...row, amount: updated } : row))
      : [
          ...draft.rows,
          { key: crypto.randomUUID(), category_id: fallback.id, amount: balance.difference },
        ];
    change({ ...draft, rows }, true);
  }
  function confirmDiscard(kind: "zero" | "single", origin: HTMLElement) {
    setTrigger(origin);
    setConfirmation(kind);
  }
  const refresh = (
    <Button
      variant="quiet"
      className="category-refresh"
      aria-label="Refresh categories"
      title="Refresh categories"
      disabled={disabled || cooling}
      onClick={onRetry}
    >
      <Icon name="refresh" />
    </Button>
  );
  return (
    <fieldset
      className={`allocation-editor allocation-${draft.mode}`}
      aria-describedby={`${id}-help${hint ? ` ${id}-hint` : ""}`}
      aria-invalid={error}
      onBlur={() => onAnnounce(draft)}
    >
      <legend className="sr-only">Allocations</legend>
      <p className="field-error" id={`${id}-help`}>
        {error && "Review all allocations. They must exactly equal the total."}
      </p>
      {hint && (
        <p className="proposal-hint" id={`${id}-hint`}>
          {hint}
        </p>
      )}
      {categories.tag === "failed" && (
        <p>
          Categories could not be loaded. Your draft is kept. Positive amounts cannot be saved until
          Categories recover.{" "}
          <button type="button" disabled={disabled || cooling} onClick={onRetry}>
            Retry Categories
          </button>
        </p>
      )}
      {categories.tag === "loading" && <p>Loading Categories…</p>}
      {draft.mode === "single" ? (
        <>
          <div className="category-control">
            <CategorySelector
              id={focusId("single")}
              label="Category"
              value={draft.rows[0]?.category_id ?? ""}
              amount={draft.fields.amount}
              direction={draft.fields.direction}
              baseline={draft.baseline?.allocations ?? []}
              load={categories}
              disabled={disabled}
              error={error}
              onChange={(category_id) => {
                change(
                  {
                    ...draft,
                    rows: [
                      {
                        key: draft.rows[0]?.key ?? crypto.randomUUID(),
                        category_id,
                        amount: total.tag === "valid" ? total.canonical : "",
                      },
                    ],
                  },
                  true,
                );
              }}
            />
            {refresh}
          </div>
          <div className="allocation-actions">
            <Button
              variant="quiet"
              disabled={disabled}
              onClick={() => change({ ...draft, mode: "split" }, true)}
            >
              Split
            </Button>
            {fallback && total.tag === "valid" && total.units > BigInt("0") && (
              <Button variant="quiet" disabled={disabled} onClick={() => assignFallback(true)}>
                Use Unclassified
              </Button>
            )}
          </div>
        </>
      ) : (
        <>
          <div className="allocation-heading">{refresh}</div>
          {draft.rows.map((row, index) => {
            const original = draft.baseline?.allocations.find(
              (item) => item.category_id === row.category_id,
            );
            const category =
              categories.tag === "ready" &&
              categories.data.find((item) => item.id === row.category_id);
            const parsed = parseDraftMoney(row.amount);
            const retained =
              category &&
              !category.is_active &&
              original &&
              parsed.tag === "valid" &&
              parsed.units === parseWireMoney(original.amount);
            return (
              <div className="allocation-row" key={row.key}>
                <CategorySelector
                  id={focusId(row.key)}
                  label={<span className="sr-only">{`Category ${index + 1}`}</span>}
                  value={row.category_id}
                  amount={row.amount}
                  direction={draft.fields.direction}
                  baseline={draft.baseline?.allocations ?? []}
                  load={categories}
                  excluded={draft.rows
                    .filter((item) => item !== row)
                    .map((item) => item.category_id)}
                  disabled={disabled}
                  error={error}
                  onChange={(category_id) =>
                    change({
                      ...draft,
                      rows: draft.rows.map((item) =>
                        item === row ? { ...item, category_id } : item,
                      ),
                    })
                  }
                />
                <Field label={<span className="sr-only">{`Allocation amount ${index + 1}`}</span>}>
                  <MoneyInput
                    currency={draft.fields.currency}
                    className="split-amount"
                    aria-label={`Allocation amount ${index + 1}`}
                    id={`${id}-${row.key}-amount`}
                    value={row.amount}
                    disabled={disabled}
                    readOnly={!!retained}
                    aria-invalid={error}
                    aria-describedby={`${id}-help${hint ? ` ${id}-hint` : ""}`}
                    onChange={(event) =>
                      change({
                        ...draft,
                        rows: draft.rows.map((item) =>
                          item === row ? { ...item, amount: event.target.value } : item,
                        ),
                      })
                    }
                    onBlur={() => {
                      if (parsed.tag === "valid")
                        change(
                          {
                            ...draft,
                            rows: draft.rows.map((item) =>
                              item === row ? { ...item, amount: parsed.canonical } : item,
                            ),
                          },
                          true,
                        );
                    }}
                  />
                </Field>
                <Button
                  variant="quiet"
                  disabled={disabled}
                  aria-label={`Remove allocation ${index + 1}`}
                  onClick={() => {
                    const rows = draft.rows.filter((item) => item !== row);
                    pendingFocus.current = rows[index]
                      ? focusId(rows[index].key)
                      : rows[index - 1]
                        ? focusId(rows[index - 1].key)
                        : `${id}-add`;
                    change({ ...draft, rows }, true);
                  }}
                >
                  <Icon name="close" />
                </Button>
                {retained && (
                  <p className="allocation-retained">
                    Inactive — retained amount is locked. Replace or remove this Category to change
                    it.
                  </p>
                )}
              </div>
            );
          })}
          <Button
            variant="quiet"
            id={`${id}-add`}
            disabled={disabled || draft.rows.length >= 100}
            onClick={() => {
              const key = crypto.randomUUID();
              pendingFocus.current = focusId(key);
              change(
                { ...draft, rows: [...draft.rows, { key, category_id: "", amount: "" }] },
                true,
              );
            }}
          >
            Add split
          </Button>
          <Button
            variant="quiet"
            disabled={disabled}
            onClick={(event) =>
              draft.rows.length
                ? confirmDiscard("single", event.currentTarget)
                : change({ ...draft, mode: "single" }, true)
            }
          >
            Remove split
          </Button>
        </>
      )}
      <p
        className={draft.mode === "split" || error ? "allocation-balance" : "sr-only"}
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {draft.mode === "split" || error ? (
          balance.tag === "balanced" ? (
            <Chip>
              <Icon name="check" />
              Balanced
            </Chip>
          ) : (
            describeBalance(draft)
          )
        ) : (
          announcement
        )}
      </p>
      {categories.tag === "ready" && !fallback && (
        <p>Unclassified is unavailable; this ledger needs attention.</p>
      )}
      {fallback &&
        total.tag === "valid" &&
        total.units > BigInt("0") &&
        draft.mode === "split" &&
        draft.rows.length === 0 && (
          <button type="button" disabled={disabled} onClick={() => assignFallback(true)}>
            Assign full amount to Unclassified
          </button>
        )}
      {fallback &&
        balance.tag === "remaining" &&
        draft.mode === "split" &&
        draft.rows.length > 0 && (
          <button
            type="button"
            disabled={
              disabled ||
              (draft.rows.length >= 100 &&
                !draft.rows.some((row) => row.category_id === fallback.id))
            }
            onClick={() => assignFallback(false)}
          >
            Assign remainder to Unclassified
          </button>
        )}
      {total.tag === "valid" && total.units === BigInt("0") && draft.rows.length > 0 && (
        <button
          type="button"
          disabled={disabled}
          onClick={(event) => confirmDiscard("zero", event.currentTarget)}
        >
          Clear allocations for zero amount
        </button>
      )}
      <ConfirmDialog
        open={confirmation !== null}
        intent="discard"
        discardTarget="allocations"
        returnFocus={trigger}
        onCancel={() => setConfirmation(null)}
        onConfirm={() => {
          change(
            { ...draft, mode: confirmation === "single" ? "single" : draft.mode, rows: [] },
            true,
          );
          setConfirmation(null);
        }}
      />
    </fieldset>
  );
}
