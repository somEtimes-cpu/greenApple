import type { MeResponse } from "../../lib/me";
import {
  BusinessDateSchema,
  DirectionSchema,
  KindSchema,
  UUIDSchema,
  type TransactionDetail,
} from "./contracts";
import { parseDraftMoney, parseWireMoney } from "./money";
import { eligibleCategory } from "./references";
import type { Category, PaymentMethod } from "./references";
export type LoadState<T> =
  { tag: "loading" } | { tag: "failed"; retryAt?: number } | { tag: "ready"; data: T };
export type ReferenceState = {
  categories: LoadState<Category[]>;
  methods: LoadState<PaymentMethod[]>;
};
export type DraftFields = {
  direction: TransactionDetail["direction"] | "";
  transaction_kind: TransactionDetail["transaction_kind"] | "";
  amount: string;
  currency: string;
  occurred_on: string;
  occurred_at: string;
  merchant_display_name: string;
  source_name: string;
  payment_method_id: string;
  notes: string;
};
export type AllocationRow = { key: string; category_id: string; amount: string };
export type Draft = {
  baseline: TransactionDetail | null;
  fields: DraftFields;
  initialFields: DraftFields;
  rows: AllocationRow[];
  mode: "single" | "split";
  dateUnavailable: boolean;
};
export type DraftErrors = Partial<Record<keyof DraftFields | "allocations" | "body", string>>;
export type Serialization =
  | { tag: "valid"; json: Record<string, unknown> }
  | { tag: "invalid"; errors: DraftErrors }
  | { tag: "unchanged" };

export function newDraft(ledger: MeResponse["ledgers"][number], now = new Date()): Draft {
  let day = "";
  try {
    const parts = new Intl.DateTimeFormat("en", {
      timeZone: ledger.timezone,
      calendar: "gregory",
      numberingSystem: "latn",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(now);
    const part = (type: string) => parts.find((value) => value.type === type)?.value ?? "";
    const candidate = `${part("year").padStart(4, "0")}-${part("month")}-${part("day")}`;
    if (BusinessDateSchema.safeParse(candidate).success) day = candidate;
  } catch {
    /* An unusable browser timezone requires an explicit business date. */
  }
  const fields: DraftFields = {
    direction: "outflow",
    transaction_kind: "purchase",
    amount: "",
    currency: ledger.base_currency,
    occurred_on: day,
    occurred_at: "",
    merchant_display_name: "",
    source_name: "",
    payment_method_id: "",
    notes: "",
  };
  return {
    baseline: null,
    fields,
    initialFields: { ...fields },
    rows: [],
    mode: "single",
    dateUnavailable: !day,
  };
}
export function editDraft(detail: TransactionDetail): Draft {
  const fields: DraftFields = {
    direction: detail.direction,
    transaction_kind: detail.transaction_kind,
    amount: detail.amount,
    currency: detail.currency,
    occurred_on: detail.occurred_on,
    occurred_at: detail.occurred_at ?? "",
    merchant_display_name: detail.merchant_display_name ?? "",
    source_name: detail.source_name ?? "",
    payment_method_id: detail.payment_method_id ?? "",
    notes: detail.notes ?? "",
  };
  return {
    baseline: detail,
    fields,
    initialFields: { ...fields },
    rows: detail.allocations.map((row) => ({ ...row, key: crypto.randomUUID() })),
    mode: "split",
    dateUnavailable: false,
  };
}

function normalizeInstant(raw: string): string | null {
  if (!raw) return null;
  const matched =
    /^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,6}))?(Z|[+-][0-9]{2}:[0-9]{2})/.exec(
      raw,
    );
  if (
    matched?.[0] !== raw ||
    raw.endsWith("-00:00") ||
    !BusinessDateSchema.safeParse(matched[1]).success
  )
    throw new Error("instant");
  const [, day, hour, minute, second, fraction = "", zone] = matched;
  if (
    Number(hour) > 23 ||
    Number(minute) > 59 ||
    Number(second) > 59 ||
    (zone !== "Z" && (Number(zone.slice(1, 3)) > 23 || Number(zone.slice(4)) > 59))
  )
    throw new Error("instant");
  const utc = new Date(`${day}T${hour}:${minute}:${second}${zone}`);
  if (!Number.isFinite(utc.getTime()) || utc.getUTCFullYear() < 1 || utc.getUTCFullYear() > 9999)
    throw new Error("instant");
  return `${utc.toISOString().slice(0, 19)}.${fraction.padEnd(6, "0")}Z`;
}
function normalized(draft: Draft) {
  const fields = draft.fields;
  const base = draft.baseline;
  const errors: DraftErrors = {};
  const json: Record<string, unknown> = {};
  const amount = parseDraftMoney(fields.amount);
  if (amount.tag !== "valid") errors.amount = amount.tag === "incomplete" ? "required" : "money";
  json.amount = amount.tag === "valid" ? amount.canonical : fields.amount;
  json.direction = fields.direction;
  json.transaction_kind = fields.transaction_kind;
  if (!DirectionSchema.safeParse(fields.direction).success) errors.direction = "direction_kind";
  if (
    !KindSchema.safeParse(fields.transaction_kind).success ||
    (fields.transaction_kind === "purchase" && fields.direction !== "outflow") ||
    (["income", "refund", "reimbursement"].includes(fields.transaction_kind) &&
      fields.direction !== "inflow")
  ) {
    errors.transaction_kind = "direction_kind";
    errors.direction = "direction_kind";
  }
  json.currency =
    base && fields.currency === base.currency
      ? base.currency
      : fields.currency.replace(/[a-z]/g, (letter) => letter.toUpperCase());
  if (
    (!base || fields.currency !== base.currency) &&
    /^[A-Z]{3}/.exec(String(json.currency))?.[0] !== json.currency
  )
    errors.currency = "currency";
  json.occurred_on = fields.occurred_on;
  if (!BusinessDateSchema.safeParse(fields.occurred_on).success) errors.occurred_on = "date";
  for (const key of [
    "occurred_at",
    "merchant_display_name",
    "source_name",
    "payment_method_id",
    "notes",
  ] as const) {
    const raw = fields[key];
    if (base && raw === (base[key] ?? "")) {
      json[key] = base[key];
      continue;
    }
    try {
      if (key === "occurred_at") {
        json[key] = normalizeInstant(raw);
        continue;
      }
      if (key === "payment_method_id") {
        if (raw && !UUIDSchema.safeParse(raw).success) throw new Error("method");
        json[key] = raw ? raw.toLowerCase() : null;
        continue;
      }
      const notes = key === "notes";
      const text = notes ? raw.replace(/\r\n?/g, "\n") : raw;
      if (
        (notes
          ? /[\p{Cs}\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/u
          : /[\p{Cc}\p{Cs}]/u
        ).test(text)
      )
        throw new Error("text");
      const trimmed = text.trim();
      if (
        Array.from(trimmed).length > (notes ? 4000 : 255) ||
        (notes && new TextEncoder().encode(trimmed).length > 16000)
      )
        throw new Error("text");
      json[key] = trimmed || null;
    } catch {
      errors[key] =
        key === "occurred_at" ? "instant" : key === "payment_method_id" ? "method" : "text";
      json[key] = raw;
    }
  }
  return { json, errors, amount };
}
function sameAllocations(draft: Draft): boolean {
  const base = draft.baseline?.allocations;
  if (!base || base.length !== draft.rows.length) return false;
  const seen = new Set<string>();
  return draft.rows.every((row) => {
    const id = row.category_id.toLowerCase();
    if (seen.has(id)) return false;
    seen.add(id);
    const value = parseDraftMoney(row.amount);
    return (
      value.tag === "valid" &&
      base.some(
        (original) =>
          original.category_id.toLowerCase() === id &&
          parseWireMoney(original.amount) === value.units,
      )
    );
  });
}
function changes(draft: Draft, json: Record<string, unknown>): Record<string, unknown> {
  const base = draft.baseline;
  if (!base) return { ...json };
  return Object.fromEntries(
    Object.entries(json).filter(([key, value]) => value !== base[key as keyof TransactionDetail]),
  );
}
export function exceedsRequestBodyLimit(json: Record<string, unknown>): boolean {
  return new TextEncoder().encode(JSON.stringify(json)).length > 65536;
}
export function validateDraft(
  draft: Draft,
  refs: ReferenceState,
): { errors: DraftErrors; json?: Record<string, unknown> } {
  const { json, errors, amount } = normalized(draft);
  const changed = changes(draft, json);
  const replacement =
    !draft.baseline ||
    !sameAllocations(draft) ||
    ["amount", "currency", "direction"].some((key) => Object.hasOwn(changed, key));
  if (draft.baseline?.status === "voided") errors.body = "voided";
  if (replacement && draft.rows.length > 100) errors.allocations = "row_limit";
  const allocations: { category_id: string; amount: string }[] = [];
  const seen = new Set<string>();
  let total = BigInt("0");
  for (const row of draft.rows) {
    const parsed = parseDraftMoney(row.amount);
    const id = row.category_id.toLowerCase();
    if (
      !UUIDSchema.safeParse(id).success ||
      seen.has(id) ||
      parsed.tag !== "valid" ||
      parsed.units === BigInt("0")
    ) {
      errors.allocations = "rows";
      continue;
    }
    seen.add(id);
    total += parsed.units;
    allocations.push({ category_id: id, amount: parsed.canonical });
    if (refs.categories.tag === "ready") {
      const category = refs.categories.data.find((item) => item.id.toLowerCase() === id);
      if (
        !category ||
        !eligibleCategory(
          category,
          draft.fields.direction,
          row.amount,
          draft.baseline?.allocations ?? [],
        )
      )
        errors.allocations = "category";
    }
  }
  if (amount.tag === "valid") {
    if (total !== amount.units || (amount.units === BigInt("0") && draft.rows.length > 0))
      errors.allocations = "balance";
    if (amount.units > BigInt("0") && refs.categories.tag !== "ready")
      errors.allocations = "categories_unavailable";
  }
  const method = json.payment_method_id;
  if (method && (!draft.baseline || method !== draft.baseline.payment_method_id)) {
    if (
      refs.methods.tag !== "ready" ||
      !refs.methods.data.some((item) => item.id.toLowerCase() === method && item.active)
    )
      errors.payment_method_id = "method";
  }
  const payload = draft.baseline ? changed : json;
  if (replacement) payload.allocations = allocations;
  if (exceedsRequestBodyLimit(payload)) errors.body = "body_size";
  return { errors, ...(Object.keys(errors).length === 0 ? { json: payload } : {}) };
}
export function serializeCreate(draft: Draft, refs: ReferenceState): Serialization {
  const result = validateDraft(draft, refs);
  return result.json
    ? { tag: "valid", json: result.json }
    : { tag: "invalid", errors: result.errors };
}
export function serializePatch(draft: Draft, refs: ReferenceState): Serialization {
  const result = validateDraft(draft, refs);
  if (!result.json || !draft.baseline) return { tag: "invalid", errors: result.errors };
  return Object.keys(result.json).length
    ? { tag: "valid", json: result.json }
    : { tag: "unchanged" };
}
export function isDirty(draft: Draft): boolean {
  if (!draft.baseline)
    return (
      draft.rows.length > 0 ||
      (Object.keys(draft.fields) as (keyof DraftFields)[]).some(
        (key) => draft.fields[key] !== draft.initialFields[key],
      )
    );
  return !sameAllocations(draft) || Object.keys(changes(draft, normalized(draft).json)).length > 0;
}
