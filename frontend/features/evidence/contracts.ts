import { z } from "zod";

export const EvidenceReviewCountSchema = z.strictObject({ count: z.number().int().nonnegative() });
import { UUIDSchema } from "../transactions/contracts";

z.config({ jitless: true });
const mediaType = z.enum(["image/jpeg", "image/png", "image/webp", "application/pdf"]);
const order = z.number().int().min(0).max(2_147_483_647);
const metadata = {
  id: UUIDSchema,
  title: z.string().max(255).nullable(),
  created_at: z.iso.datetime(),
};
const bundleStatus = z.enum([
  "uploaded",
  "queued",
  "preprocessing",
  "extracting",
  "interpreting",
  "review_required",
  "ready",
  "saved",
  "failed",
]);
export const EvidenceProcessingSchema = z.strictObject({ id: UUIDSchema, status: bundleStatus });
export const EvidenceFileSchema = z
  .strictObject({
    id: UUIDSchema,
    file_order: order,
    media_type: mediaType,
    state: z.enum(["processed", "not_processed", "document", "failed"]),
  })
  .refine((file) => (file.media_type === "application/pdf") === (file.state === "document"));
export const EvidenceListSchema = z
  .strictObject({
    items: z
      .array(
        z.strictObject({
          ...metadata,
          status: bundleStatus,
          pending_proposal_id: UUIDSchema.nullable(),
          file_count: z.number().int().nonnegative(),
          first_file: EvidenceFileSchema.nullable(),
        }),
      )
      .max(50),
    next_cursor: UUIDSchema.nullable(),
  })
  .refine(
    (page) =>
      new Set(page.items.map((item) => item.id)).size === page.items.length &&
      (page.next_cursor === null || page.items.at(-1)?.id === page.next_cursor),
  );
export const EvidenceBundleSchema = z
  .strictObject({
    ...metadata,
    status: bundleStatus,
    pending_proposal_id: UUIDSchema.nullable(),
    files: z.array(EvidenceFileSchema).max(100),
    next_file_order: order.nullable(),
  })
  .refine(
    (bundle) =>
      new Set(bundle.files.map((file) => file.id)).size === bundle.files.length &&
      bundle.files.every(
        (file, index) => index === 0 || file.file_order > bundle.files[index - 1].file_order,
      ) &&
      (bundle.next_file_order === null ||
        bundle.files.at(-1)?.file_order === bundle.next_file_order),
  );
export const EvidenceUploadSchema = z.strictObject({
  id: UUIDSchema,
  status: z.literal("uploaded"),
  files: z
    .array(
      z.strictObject({
        id: UUIDSchema,
        file_order: order,
        media_type: mediaType,
        sha256: z.string().regex(/^[0-9a-f]{64}$/),
        byte_size_original: z
          .number()
          .int()
          .positive()
          .max(20 * 1024 * 1024),
      }),
    )
    .min(1)
    .max(20),
});
export const EvidenceImageSchema = z.custom<Blob>((value) => value instanceof Blob);
export const EvidenceReorderSchema = z
  .strictObject({ file_ids: z.array(UUIDSchema).min(1) })
  .refine((body) => new Set(body.file_ids).size === body.file_ids.length);
export type EvidenceFile = z.infer<typeof EvidenceFileSchema>;
export type EvidenceList = z.infer<typeof EvidenceListSchema>;
export type EvidenceBundle = z.infer<typeof EvidenceBundleSchema>;
export type EvidenceVariant = "thumbnail" | "archival";
export function needsProcessingRecovery(bundle: EvidenceBundle, stalled: boolean) {
  return (
    bundle.status === "failed" ||
    bundle.status === "review_required" ||
    bundle.files.some((file) => file.state === "failed") ||
    (stalled &&
      ["queued", "preprocessing", "extracting", "interpreting"].includes(bundle.status)) ||
    ((stalled || bundle.status === "uploaded") &&
      bundle.files.some((file) => file.state === "not_processed"))
  );
}
export function isReorderable(bundle: EvidenceBundle) {
  return (
    bundle.status === "uploaded" || bundle.status === "queued" || bundle.status === "preprocessing"
  );
}

export const TransactionEvidenceLinkSchema = z.strictObject({
  transaction_id: UUIDSchema,
  evidence_bundle_id: UUIDSchema,
  relation_type: z.literal("supports"),
  created_at: z.iso.datetime(),
});
export type EvidenceSummary = EvidenceList["items"][number];
