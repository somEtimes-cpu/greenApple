import { expect, test } from "vitest";
import { ApiFailure } from "../../lib/api";
import { EvidenceBundleSchema, EvidenceFileSchema, EvidenceListSchema, EvidenceUploadSchema } from "../../features/evidence/contracts";
import { evidenceUploadError, getEvidenceBundle, getEvidenceImage, listEvidence, uploadEvidence, uploadSelectionError } from "../../features/evidence/api";
import { bundle, evidenceEnvironment, ledger, list, uploaded } from "./evidence-support";

test("evidence wire contracts reject extra private fields, invalid states, unordered pages and cursors", () => {
  expect(EvidenceListSchema.safeParse(list).success).toBe(true);
  expect(EvidenceBundleSchema.safeParse(bundle).success).toBe(true);
  expect(EvidenceUploadSchema.safeParse(uploaded).success).toBe(true);
  for (const file of [{ ...bundle.files[0], storage_key: "private" }, { ...bundle.files[0], state: "ready" }, { ...bundle.files[0], state: "document" }, { ...bundle.files[2], state: "processed" }]) expect(EvidenceFileSchema.safeParse(file).success).toBe(false);
  expect(EvidenceBundleSchema.safeParse({ ...bundle, files: [...bundle.files].reverse() }).success).toBe(false);
  expect(EvidenceBundleSchema.safeParse({ ...bundle, next_file_order: 12 }).success).toBe(false);
  expect(EvidenceListSchema.safeParse({ ...list, next_cursor: ledger.id }).success).toBe(false);
  expect(EvidenceListSchema.safeParse({ ...list, items: Array(51).fill(list.items[0]) }).success).toBe(false);
});

test("client fixes bounded paths, uses multipart without JSON and never requests direct storage URLs", async () => {
  const { request, auth } = evidenceEnvironment(); const signal = new AbortController().signal;
  await listEvidence(auth.request, ledger.id, signal, bundle.id);
  await getEvidenceBundle(auth.request, ledger.id, bundle.id, signal);
  await getEvidenceImage(auth.request, ledger.id, bundle.files[0].id, "archival", signal);
  const file = new File(["synthetic"], "synthetic.png", { type: "image/png" });
  await uploadEvidence(auth.request, ledger.id, [file], signal);
  const options = request.mock.calls.map(([options]) => options);
  expect(options.every((option) => option.cache === "no-store" && option.signal === signal)).toBe(true);
  expect(options[0].path).toBe(`/api/v1/ledgers/${ledger.id}/evidence/bundles?limit=20&cursor=${bundle.id}`);
  expect(options[2].responseType).toBe("image");
  expect(options[3].json).toBeUndefined(); expect(options[3].multipart?.getAll("files")).toEqual([file]);
  const count = request.mock.calls.length;
  expect(() => listEvidence(auth.request, "../private", signal)).toThrow(ApiFailure);
  await expect(getEvidenceBundle(auth.request, ledger.id, bundle.id, signal, -2)).rejects.toMatchObject({ kind: "contract" });
  expect(request).toHaveBeenCalledTimes(count);
});

test("bundle responses must match their requested identity and page boundary", async () => {
  const { request, auth } = evidenceEnvironment(); const signal = new AbortController().signal;
  request.mockImplementationOnce(async (options) => options.schema.parse({ ...bundle, id: ledger.id }));
  await expect(getEvidenceBundle(auth.request, ledger.id, bundle.id, signal)).rejects.toMatchObject({ kind: "contract" });
  await expect(getEvidenceBundle(auth.request, ledger.id, bundle.id, signal, 1)).rejects.toMatchObject({ kind: "contract" });
});

test("selection caps are only early feedback and upload errors use fixed copy", () => {
  const file = new File(["synthetic"], "synthetic.png", { type: "image/png" });
  expect(uploadSelectionError([file])).toBeNull();
  expect(uploadSelectionError([])).toBeTruthy(); expect(uploadSelectionError(Array(21).fill(file))).toContain("20");
  expect(uploadSelectionError([new File(["x"], "receipt.exe", { type: "application/octet-stream" })])).toContain("JPEG");
  expect(uploadSelectionError([new File([], "empty.png", { type: "image/png" })])).toContain("empty");
  const large = { ...file, type: "image/png", size: 20 * 1024 * 1024 + 1 } as File;
  expect(uploadSelectionError([large])).toContain("20 MiB");
  expect(uploadSelectionError(Array(6).fill({ ...large, size: 20 * 1024 * 1024 }))).toContain("100 MiB");
  for (const code of ["duplicate_evidence_file", "invalid_evidence_file", "unsupported_evidence_type", "evidence_file_count_exceeded", "evidence_file_too_large", "evidence_bundle_too_large", "request_body_too_large", "validation_error"]) {
    expect(evidenceUploadError(Object.assign(new ApiFailure("http", 422, code), { message: "private backend copy" }))).not.toContain("private");
  }
  expect(evidenceUploadError(new Error("private backend copy"))).toBe("The upload could not be accepted.");
});
