import { z } from "zod";
import { ApiFailure } from "../../lib/api";
import type { ResourceRequest } from "../transactions/api";
import { UUIDSchema } from "../transactions/contracts";
import {
  MappingPageSchema,
  MerchantPageSchema,
  ProfileSchema,
  RuleInputSchema,
  RulePageSchema,
  RuleSchema,
  type RuleInput,
} from "./contracts";

function checked<T>(schema: z.ZodType<T>, value: unknown): T {
  const result = schema.safeParse(value);
  if (!result.success) throw new ApiFailure("contract");
  return result.data;
}
function base(ledgerId: string) {
  return `/api/v1/ledgers/${checked(UUIDSchema, ledgerId)}`;
}
function query(cursor?: string, key = "cursor") {
  const params = new URLSearchParams({ limit: "20" });
  if (cursor) params.set(key, checked(UUIDSchema, cursor));
  return params;
}
export async function listRules(
  request: ResourceRequest,
  ledgerId: string,
  cursor?: string,
  signal?: AbortSignal,
) {
  return checked(
    RulePageSchema,
    await request({
      path: `${base(ledgerId)}/category-preferences?${query(cursor, "after")}`,
      schema: RulePageSchema,
      signal,
      cache: "no-store",
    }),
  );
}
export async function saveRule(
  request: ResourceRequest,
  ledgerId: string,
  input: RuleInput,
  id?: string,
) {
  const result = checked(
    RuleSchema,
    await request({
      path: `${base(ledgerId)}/category-preferences${id ? `/${checked(UUIDSchema, id)}` : ""}`,
      method: id ? "PATCH" : "POST",
      json: checked(RuleInputSchema, input),
      schema: RuleSchema,
      cache: "no-store",
    }),
  );
  if (
    (id && result.id !== id) ||
    result.source !== "user" ||
    result.preferred_category_id !== input.preferred_category_id
  )
    throw new ApiFailure("contract");
  return result;
}
export async function deleteLearned(
  request: ResourceRequest,
  ledgerId: string,
  kind: "rule" | "mapping",
  id: string,
) {
  return checked(
    z.undefined(),
    await request({
      path: `${base(ledgerId)}/${kind === "rule" ? "category-preferences" : "merchant-item-mappings"}/${checked(UUIDSchema, id)}`,
      method: "DELETE",
      schema: z.undefined(),
      cache: "no-store",
    }),
  );
}
export async function listMappings(
  request: ResourceRequest,
  ledgerId: string,
  cursor?: string,
  merchantId?: string,
  signal?: AbortSignal,
) {
  const params = query(cursor);
  if (merchantId) params.set("merchant_id", checked(UUIDSchema, merchantId));
  const page = checked(
    MappingPageSchema,
    await request({
      path: `${base(ledgerId)}/merchant-item-mappings?${params}`,
      schema: MappingPageSchema,
      signal,
      cache: "no-store",
    }),
  );
  if (merchantId && page.items.some((item) => item.merchant_id !== merchantId))
    throw new ApiFailure("contract");
  return page;
}
export async function listMerchants(
  request: ResourceRequest,
  ledgerId: string,
  search: string,
  cursor?: string,
  signal?: AbortSignal,
) {
  const params = query(cursor);
  params.set("query", checked(z.string().max(255), search));
  return checked(
    MerchantPageSchema,
    await request({
      path: `${base(ledgerId)}/merchants?${params}`,
      schema: MerchantPageSchema,
      signal,
      cache: "no-store",
    }),
  );
}
export async function getProfile(
  request: ResourceRequest,
  ledgerId: string,
  id: string,
  signal?: AbortSignal,
) {
  const result = checked(
    ProfileSchema,
    await request({
      path: `${base(ledgerId)}/merchants/${checked(UUIDSchema, id)}/category-profile`,
      schema: ProfileSchema,
      signal,
      cache: "no-store",
    }),
  );
  if (result.merchant_id !== id) throw new ApiFailure("contract");
  return result;
}
export function learnedError(error: unknown) {
  if (error instanceof ApiFailure) {
    if (error.status === 409)
      return "A rule already exists for this concept. Refresh the rules to review it.";
    if (error.status === 422) return "Check the concept and category before saving.";
    if (error.status === 404) return "This entry is no longer available. Refresh the list.";
    if (error.status === 429) return "Too many changes. Wait a moment before trying again.";
    if (error.status === 403) return "You do not have permission to change these entries.";
  }
  return "The operation could not be confirmed. Refresh the saved entries before trying again.";
}
