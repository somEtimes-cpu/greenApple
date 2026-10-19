import { expect, test, vi } from "vitest";
import {
  attachTransactionEvidence,
  detachTransactionEvidence,
  listTransactionEvidence,
} from "../../features/evidence/transaction-api";
import { TransactionEvidenceLinkSchema } from "../../features/evidence/contracts";
import type { ApiRequest } from "../../lib/api";
import { ApiFailure } from "../../lib/api";
import { bundle, list, ledger, user } from "./evidence-support";

const signal = new AbortController().signal;
const link = {
  transaction_id: user.id,
  evidence_bundle_id: bundle.id,
  relation_type: "supports",
  created_at: bundle.created_at,
};
test("attachment link validates relation and rejects private metadata", () => {
  expect(TransactionEvidenceLinkSchema.safeParse(link).success).toBe(true);
  expect(TransactionEvidenceLinkSchema.safeParse({ ...link, relation_type: "other" }).success).toBe(
    false,
  );
  expect(TransactionEvidenceLinkSchema.safeParse({ ...link, ledger_id: ledger.id }).success).toBe(
    false,
  );
});
test("client validates IDs, bounds candidate lookup and checks returned identities", async () => {
  const request = vi.fn(async (options: ApiRequest<unknown>): Promise<unknown> =>
    options.schema.parse(link),
  );
  const send = async <T>(options: ApiRequest<T>): Promise<T> =>
    options.schema.parse(await request(options));
  await attachTransactionEvidence(send, ledger.id, user.id, bundle.id, signal);
  expect(request.mock.calls[0]).toEqual([
    expect.objectContaining({ method: "PUT", signal, cache: "no-store" }),
  ]);
  await detachTransactionEvidence(send, ledger.id, user.id, bundle.id, signal);
  expect(request.mock.calls[1]).toEqual([expect.objectContaining({ method: "DELETE" })]);
  expect(request.mock.calls.every(([options]) => !("json" in options))).toBe(true);
  request.mockImplementationOnce(async (options) =>
    options.schema.parse({ ...link, transaction_id: ledger.id }),
  );
  await expect(
    attachTransactionEvidence(send, ledger.id, user.id, bundle.id, signal),
  ).rejects.toBeInstanceOf(ApiFailure);
  await expect(
    attachTransactionEvidence(send, "bad", user.id, bundle.id, signal),
  ).rejects.toBeInstanceOf(ApiFailure);
  const read = vi.fn(async (options: ApiRequest<unknown>): Promise<unknown> =>
    options.schema.parse(list),
  );
  const readSend = async <T>(options: ApiRequest<T>): Promise<T> =>
    options.schema.parse(await read(options));
  await listTransactionEvidence(readSend, ledger.id, user.id, signal, { bundleIds: [bundle.id] });
  expect(read.mock.calls[0]).toEqual([
    expect.objectContaining({ path: expect.stringContaining(`bundle_ids=${bundle.id}`) }),
  ]);
  await expect(
    listTransactionEvidence(readSend, ledger.id, user.id, signal, {
      bundleIds: Array(21).fill(bundle.id),
    }),
  ).rejects.toBeInstanceOf(ApiFailure);
});
