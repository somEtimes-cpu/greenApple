import { z } from "zod";
import { UUIDSchema } from "../transactions/contracts";

z.config({ jitless: true });
const count = z.number().int().nonnegative().max(Number.MAX_SAFE_INTEGER);
const timestamp = z.iso.datetime({ offset: true });
const confidence = z.string().regex(/^(?:0\.[0-9]{4}|1\.0000)$/);
export const ShareSchema = z.string().regex(/^(?:0\.[0-9]{8}|1\.00000000)$/);
export const RuleInputSchema = z.strictObject({
  concept_key: z
    .string()
    .trim()
    .min(1)
    .max(64)
    .refine((value) => !/[\p{Cc}\p{Cs}]/u.test(value)),
  preferred_category_id: UUIDSchema,
});
export const RuleSchema = z.strictObject({
  id: UUIDSchema,
  concept_key: z.string().min(1).max(64),
  preferred_category_id: UUIDSchema,
  source: z.enum(["user", "learned"]),
  confidence,
  observation_count: count,
  created_by_user_id: UUIDSchema.nullable(),
  created_at: timestamp,
  updated_at: timestamp,
});
export const RulePageSchema = z.strictObject({
  preferences: z.array(RuleSchema).max(100),
  next_after: UUIDSchema.nullable(),
});
export const MappingSchema = z.strictObject({
  id: UUIDSchema,
  merchant_id: UUIDSchema,
  merchant_name: z.string(),
  descriptor_example: z.string(),
  preferred_category_id: UUIDSchema.nullable(),
  category_name: z.string().nullable(),
  observation_count: count.min(1),
  correction_count: count,
  confidence,
  last_seen_at: timestamp,
});
export const MappingPageSchema = z.strictObject({
  items: z.array(MappingSchema).max(100),
  next_cursor: UUIDSchema.nullable(),
});
export const MerchantPageSchema = z.strictObject({
  items: z
    .array(z.strictObject({ id: UUIDSchema, name: z.string(), transaction_count: count }))
    .max(100),
  next_cursor: UUIDSchema.nullable(),
});
export const ProfileSchema = z.strictObject({
  merchant_id: UUIDSchema,
  merchant_name: z.string(),
  as_of: z.iso.date(),
  categories: z
    .array(
      z.strictObject({
        category_id: UUIDSchema,
        category_name: z.string(),
        transaction_count: count,
        share: ShareSchema,
      }),
    )
    .max(500),
});
export type Rule = z.infer<typeof RuleSchema>;
export type RuleInput = z.infer<typeof RuleInputSchema>;
export type Mapping = z.infer<typeof MappingSchema>;
export type Profile = z.infer<typeof ProfileSchema>;
