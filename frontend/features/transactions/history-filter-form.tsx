"use client";

import { useEffect, useState, type ReactNode } from "react";
import { MoneyInput } from "../../components/ui/money-input";
import { useReadCooldown, useTransactionWorkspace } from "./workspace";
import {
  historyFilterFields,
  reimbursementStatuses,
  selectedHistoryIds,
  type HistoryFilterField,
} from "./history-filters";
import { paymentLabel } from "./references";

export function HistoryFilterForm({
  cooling,
  expanded,
  onApplied,
  onInvalid,
}: {
  cooling: boolean;
  expanded: boolean;
  onApplied: () => void;
  onInvalid: () => void;
}) {
  const {
    state,
    getSnapshot,
    updateHistoryFilterDraft,
    applyHistoryFilters,
    clearHistoryFilters,
    refreshCategories,
    refreshMethods,
  } = useTransactionWorkspace();
  const draft = state.historyFilterDraft;
  const errors = state.historyFilterErrors;
  useEffect(() => {
    if (!expanded) return;
    const first = historyFilterFields.find((name) => errors[name]);
    if (first) document.getElementById(`history-${first}`)?.focus();
  }, [expanded, errors]);
  const categories = state.refs.categories.tag === "ready" ? state.refs.categories.data : [];
  const methods = state.refs.methods.tag === "ready" ? state.refs.methods.data : [];
  const categoryIds = selectedHistoryIds(draft.category_id);
  const methodIds = selectedHistoryIds(draft.payment_method_id);
  const categoriesCooling = useReadCooldown(
    state.refs.categories.tag === "failed" ? state.refs.categories.retryAt : 0,
  );
  const methodsCooling = useReadCooldown(
    state.refs.methods.tag === "failed" ? state.refs.methods.retryAt : 0,
  );
  function update(field: HistoryFilterField, value: string | readonly string[]) {
    updateHistoryFilterDraft({ ...draft, [field]: value });
  }
  function field(name: HistoryFilterField, label: string, control: ReactNode) {
    return (
      <div className="form-field" key={name}>
        <label htmlFor={`history-${name}`}>{label}</label>
        {control}
        {errors[name] && (
          <p className="field-help" id={`history-${name}-error`}>
            {errors[name]}
          </p>
        )}
      </div>
    );
  }
  function attributes(name: HistoryFilterField) {
    return {
      id: `history-${name}`,
      "aria-invalid": !!errors[name],
      "aria-describedby": errors[name] ? `history-${name}-error` : undefined,
    };
  }
  function select(
    name: HistoryFilterField,
    label: string,
    options: [string, string][],
    all: string,
  ) {
    return field(
      name,
      label,
      <select
        {...attributes(name)}
        value={name === "status" && draft.status === "all" ? "" : ((draft[name] as string) ?? "")}
        onChange={(event) => update(name, event.target.value)}
      >
        <option value="">{all}</option>
        {options.map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>,
    );
  }
  function pick(
    name: "category_id" | "payment_method_id",
    values: readonly string[],
    options: [string, string][],
    label: string,
    ready: boolean,
  ) {
    const choices = new Map(options);
    for (const value of values)
      if (!choices.has(value))
        choices.set(
          value,
          name === "category_id"
            ? (state.historyCategoryLabels[value] ?? "Selected category unavailable")
            : "Selected payment method unavailable",
        );
    return field(
      name,
      label,
      <select
        {...attributes(name)}
        multiple
        value={values.length ? [...values] : [""]}
        disabled={!ready}
        onChange={(event) => {
          const next = Array.from(
            event.currentTarget.selectedOptions,
            (option) => option.value,
          ).filter(Boolean);
          update(name, next.length === 1 ? next[0] : next.length ? next : "");
        }}
      >
        <option value="">
          {name === "category_id" ? "All categories" : "All payment methods"}
        </option>
        {[...choices].map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>,
    );
  }
  return (
    <form
      className="history-filters"
      aria-label="Filter transaction history"
      autoComplete="off"
      noValidate
      onSubmit={async (event) => {
        event.preventDefault();
        if (cooling) return;
        const read = applyHistoryFilters();
        const currentErrors = getSnapshot().historyFilterErrors;
        const first = historyFilterFields.find((name) => currentErrors[name]);
        if (first) {
          const control = document.getElementById(`history-${first}`);
          if (control) control.focus();
          else onInvalid();
        } else onApplied();
        await read;
      }}
    >
      <fieldset>
        <legend>Filter history</legend>
        <div className="history-filter-fields">
          {(["date_from", "date_to"] as const).map((name) =>
            field(
              name,
              name === "date_from" ? "From date" : "To date",
              <input
                {...attributes(name)}
                type="date"
                min="0001-01-01"
                max="9999-12-31"
                value={draft[name]}
                onChange={(event) => update(name, event.target.value)}
              />,
            ),
          )}
          {select(
            "direction",
            "Direction",
            [
              ["outflow", "Money out"],
              ["inflow", "Money in"],
            ],
            "All directions",
          )}
          {pick(
            "category_id",
            categoryIds,
            categories.map((category) => [
              category.id,
              state.historyCategoryLabels[category.id.toLowerCase()] ?? category.name,
            ]),
            "Category",
            state.refs.categories.tag === "ready",
          )}
          {expanded && (
            <>
              {field(
                "merchant_q",
                "Merchant text",
                <input
                  {...attributes("merchant_q")}
                  value={draft.merchant_q ?? ""}
                  maxLength={255}
                  onChange={(event) => update("merchant_q", event.target.value)}
                />,
              )}
              <HistoryMerchantPicker key={state.ledger?.id} />
              {pick(
                "payment_method_id",
                methodIds,
                methods.map((method) => [method.id, paymentLabel(method)]),
                "Payment methods",
                state.refs.methods.tag === "ready",
              )}
              {(["amount_min", "amount_max"] as const).map((name) =>
                field(
                  name,
                  name === "amount_min" ? "Minimum amount" : "Maximum amount",
                  <MoneyInput
                    {...attributes(name)}
                    value={draft[name] ?? ""}
                    onChange={(event) => update(name, event.target.value)}
                  />,
                ),
              )}
              <p className="field-help">
                Amount bounds apply to each transaction in its recorded currency.
              </p>
              {select(
                "kind",
                "Transaction kind",
                ["purchase", "income", "refund", "reimbursement", "transfer", "adjustment"].map(
                  (value) => [value, value[0].toUpperCase() + value.slice(1)],
                ),
                "All kinds",
              )}
              {select(
                "status",
                "Transaction status",
                [
                  ["confirmed", "Confirmed"],
                  ["voided", "Voided"],
                ],
                "All statuses",
              )}
              {select(
                "has_evidence",
                "Evidence",
                [
                  ["true", "Has evidence"],
                  ["false", "No evidence"],
                ],
                "Any evidence status",
              )}
              {field(
                "reimbursement",
                "Reimbursement",
                <select
                  {...attributes("reimbursement")}
                  value={
                    draft.reimbursement?.startsWith("group:")
                      ? "group:"
                      : (draft.reimbursement ?? "")
                  }
                  onChange={(event) => update("reimbursement", event.target.value)}
                >
                  <option value="">Any reimbursement status</option>
                  <option value="any">In a reimbursement group</option>
                  <option value="none">No reimbursement group</option>
                  {reimbursementStatuses.map((status) => (
                    <option key={status} value={`status:${status}`}>
                      {status.replaceAll("_", " ")}
                    </option>
                  ))}
                  <option value="group:">Specific group</option>
                </select>,
              )}
              {draft.reimbursement?.startsWith("group:") && (
                <div className="form-field">
                  <label htmlFor="history-reimbursement-group">Reimbursement group ID</label>
                  <input
                    id="history-reimbursement-group"
                    value={draft.reimbursement.slice(6)}
                    aria-invalid={!!errors.reimbursement}
                    aria-describedby={
                      errors.reimbursement ? "history-reimbursement-error" : undefined
                    }
                    onChange={(event) => update("reimbursement", `group:${event.target.value}`)}
                  />
                </div>
              )}
              {select(
                "refund_linked",
                "Refund link",
                [
                  ["true", "Has refund link"],
                  ["false", "No refund link"],
                ],
                "Any refund link status",
              )}
            </>
          )}
        </div>
      </fieldset>
      {state.refs.categories.tag !== "ready" && (
        <p className="field-help" role="status">
          {state.refs.categories.tag === "loading" ? (
            "Loading categories…"
          ) : (
            <>
              Categories could not be loaded. Category selections are kept; other filters remain
              available.{" "}
              <button
                className="text-button"
                type="button"
                disabled={categoriesCooling}
                onClick={refreshCategories}
              >
                Retry categories
              </button>
            </>
          )}
        </p>
      )}
      {expanded && state.refs.methods.tag !== "ready" && (
        <p className="field-help" role="status">
          {state.refs.methods.tag === "loading" ? (
            "Loading payment methods…"
          ) : (
            <>
              Payment methods could not be loaded. Selections are kept.{" "}
              <button
                className="text-button"
                type="button"
                disabled={methodsCooling}
                onClick={refreshMethods}
              >
                Retry payment methods
              </button>
            </>
          )}
        </p>
      )}
      {Object.keys(errors).length > 0 && (
        <p role="alert">
          Review the filter fields. The applied filters and results have not changed.
        </p>
      )}
      <div className="history-filter-actions">
        <button className="button-primary" type="submit" aria-disabled={cooling}>
          Apply filters
        </button>
        <button
          type="button"
          aria-disabled={cooling}
          onClick={() => {
            if (!cooling) void clearHistoryFilters();
          }}
        >
          {expanded ? "Clear all" : "Clear filters"}
        </button>
      </div>
    </form>
  );
}

function HistoryMerchantPicker() {
  const { state, updateHistoryFilterDraft, searchHistoryMerchants, cancelHistoryMerchants } =
    useTransactionWorkspace();
  const [query, setQuery] = useState("");
  useEffect(() => cancelHistoryMerchants, [cancelHistoryMerchants]);
  const resource = state.historyMerchants;
  const selected = selectedHistoryIds(state.historyFilterDraft.merchant_id);
  const options = new Map(
    resource.tag === "ready"
      ? resource.data.items.map((merchant) => [
          merchant.id.toLowerCase(),
          merchant.name,
        ])
      : [],
  );
  for (const id of selected)
    if (!options.has(id))
      options.set(id, state.historyMerchantLabels[id] ?? "Selected merchant unavailable");
  const cooling = useReadCooldown(resource.tag === "failed" ? resource.retryAt : 0);
  return (
    <div className="form-field history-merchant-picker">
      <label htmlFor="history-merchant-search">Find merchant</label>
      <input
        id="history-merchant-search"
        value={resource.tag === "idle" ? "" : query}
        maxLength={255}
        aria-describedby="history-merchant-help"
        onChange={(event) => {
          setQuery(event.target.value);
          if (!cooling) void searchHistoryMerchants(event.target.value);
        }}
      />
      <p id="history-merchant-help" className="field-help">
        Search to choose up to 20 merchants. Merchant text filters the saved transaction name.
      </p>
      <label htmlFor="history-merchant_id">Merchants</label>
      <select
        id="history-merchant_id"
        multiple
        value={[...selected]}
        aria-invalid={!!state.historyFilterErrors.merchant_id}
        aria-describedby={
          state.historyFilterErrors.merchant_id ? "history-merchant_id-error" : undefined
        }
        onChange={(event) => {
          const next = Array.from(event.currentTarget.selectedOptions, (option) => option.value);
          updateHistoryFilterDraft({
            ...state.historyFilterDraft,
            merchant_id: next.length === 1 ? next[0] : next,
          });
        }}
      >
        {[...options].map(([id, name]) => (
          <option key={id} value={id}>
            {name}
          </option>
        ))}
      </select>
      {state.historyFilterErrors.merchant_id && (
        <p id="history-merchant_id-error" className="field-help">
          {state.historyFilterErrors.merchant_id}
        </p>
      )}
      <p role="status" className="field-help">
        {resource.tag === "loading"
          ? "Loading merchants…"
          : resource.tag === "failed"
            ? resource.error
            : resource.tag === "ready" && resource.data.items.length === 0
              ? "No matching merchants."
              : resource.tag === "ready" && resource.data.next_cursor
                ? "Showing 20 merchants. Refine your search for more."
                : ""}
      </p>
      {resource.tag === "failed" && (
        <button
          type="button"
          disabled={cooling}
          onClick={() => {
            void searchHistoryMerchants(query);
          }}
        >
          Retry merchants
        </button>
      )}
    </div>
  );
}
