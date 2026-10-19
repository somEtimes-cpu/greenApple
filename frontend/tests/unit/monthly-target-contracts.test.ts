import { afterEach, expect, test, vi } from "vitest";
import type { ApiRequest } from "../../lib/api";
import { ApiFailure, requestApi } from "../../lib/api";
import {
  clearMonthlyTarget,
  createMonthlyTarget,
  isDefiniteTargetRejection,
  loadMonthlyTarget,
  patchMonthlyTarget,
  targetError,
} from "../../features/targets/api";
import {
  MonthlyTargetSchema,
  TargetAmountInputSchema,
  TargetClearedSchema,
  TargetCurrencySchema,
  TargetMoneySchema,
  TargetNotesSchema,
  TargetSelectionSchema,
} from "../../features/targets/contracts";

const ledgerId = "00000000-0000-4000-8000-000000000001";
const target = {
  id: "00000000-0000-4000-8000-000000000002",
  month: "2026-09",
  currency: "USD",
  target_amount: "0.0000",
  notes: null,
  created_at: "2026-09-01T00:00:00.000000Z",
  updated_at: "2026-09-01T00:00:00.000000Z",
};
const key = { month: target.month, currency: target.currency };
afterEach(() => vi.unstubAllGlobals());

test.each([
  [409, "monthly_target_state_conflict"],
  [503, "monthly_target_unavailable"],
] as const)("shared transport preserves target error %s/%s", async (status, code) => {
  const credential = {
    accessToken: "synthetic-only",
    principal: "A",
    revision: 1,
    expiresAt: Date.now() + 60_000,
  };
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ error: { code, message: "fixed", details: {} } }, { status }),
      ),
  );
  await expect(
    requestApi(
      { path: `/api/v1/ledgers/${ledgerId}/monthly-targets`, schema: TargetSelectionSchema },
      {
        readCredential: async () => credential,
        reconcile: () => {},
        isCurrent: () => true,
      },
    ),
  ).rejects.toMatchObject({ status, code });
});

test.each(["0", "0.0000", "12.34", "999999999999999.9999"])(
  "target input accepts exact money %s",
  (value) => {
    expect(TargetAmountInputSchema.safeParse(value).success).toBe(true);
  },
);
test.each([
  0,
  true,
  null,
  "",
  "-0",
  "-0.0000",
  "+1",
  " 1",
  "1\n",
  "1e2",
  "1,000",
  "01",
  ".1",
  "1.",
  "1.00000",
  "1000000000000000",
  "NaN",
  "１２",
  "١",
])("target input rejects malformed money %s", (value) => {
  expect(TargetAmountInputSchema.safeParse(value).success).toBe(false);
});
test("canonical response money, timestamps, notes and selected identity are strict", () => {
  expect(MonthlyTargetSchema.parse(target)).toEqual(target);
  for (const target_amount of ["0", "-0.0000", "1.00000", 0])
    expect(MonthlyTargetSchema.safeParse({ ...target, target_amount }).success).toBe(false);
  expect(TargetMoneySchema.safeParse("999999999999999.9999").success).toBe(true);
  for (const currency of ["usd", "US", "USD\n", "XTS", "XXX"])
    expect(TargetCurrencySchema.safeParse(currency).success).toBe(false);
  for (const created_at of [
    "0000-01-01T00:00:00.000000Z",
    "2026-02-30T00:00:00.000000Z",
    "2026-09-01T00:00:00Z",
    "2026-09-01T00:00:00.000000+00:00",
  ])
    expect(MonthlyTargetSchema.safeParse({ ...target, created_at }).success).toBe(false);
  expect(MonthlyTargetSchema.safeParse({ ...target, ledger_id: ledgerId }).success).toBe(false);
  expect(MonthlyTargetSchema.safeParse({ ...target, notes: " trimmed " }).success).toBe(false);
  expect(
    TargetSelectionSchema.safeParse({ ...key, target: { ...target, currency: "EUR" } }).success,
  ).toBe(false);
  expect(TargetSelectionSchema.parse({ ...key, target: null }).target).toBeNull();
  expect(TargetSelectionSchema.parse({ ...key, target }).target?.target_amount).toBe("0.0000");
  expect(TargetClearedSchema.safeParse({ cleared: true, id: target.id }).success).toBe(false);
});
test("notes count Unicode code points after trimming and preserve escaped text", () => {
  expect(TargetNotesSchema.parse("")).toBeNull();
  expect(TargetNotesSchema.parse(" \n ")).toBeNull();
  expect(TargetNotesSchema.parse(` ${"😀".repeat(500)} `)).toBe("😀".repeat(500));
  for (const note of ["😀".repeat(501), "a\nb", "a\tb", "a\u0000b", "a\ud800b", 3])
    expect(TargetNotesSchema.safeParse(note).success).toBe(false);
  expect(TargetNotesSchema.parse(" <script>fictional</script> ")).toBe(
    "<script>fictional</script>",
  );
});
test("target API validates requests and response echoes, with exact methods and DELETE JSON", async () => {
  let response: unknown = { ...key, target };
  const calls: ApiRequest<unknown>[] = [];
  const request = async <T>(options: ApiRequest<T>): Promise<T> => {
    calls.push(options);
    return options.schema.parse(response);
  };
  await loadMonthlyTarget(request, ledgerId, key);
  expect(calls.at(-1)).toMatchObject({
    path: `/api/v1/ledgers/${ledgerId}/monthly-targets?month=2026-09&currency=USD`,
    method: "GET",
    cache: "no-store",
  });
  response = target;
  await createMonthlyTarget(request, ledgerId, { ...key, target_amount: "0", notes: " " });
  expect(calls.at(-1)).toMatchObject({
    method: "POST",
    json: { ...key, target_amount: "0", notes: null },
    cache: "no-store",
  });
  await patchMonthlyTarget(request, ledgerId, target, { notes: null });
  expect(calls.at(-1)).toMatchObject({
    path: `/api/v1/ledgers/${ledgerId}/monthly-targets/${target.id}`,
    method: "PATCH",
    json: { notes: null },
  });
  response = { cleared: true };
  await clearMonthlyTarget(request, ledgerId, target.id);
  expect(calls.at(-1)).toMatchObject({ method: "DELETE", cache: "no-store" });
  expect(calls.at(-1)).not.toHaveProperty("json");
  const count = calls.length;
  await expect(loadMonthlyTarget(request, "foreign/path", key)).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(
    createMonthlyTarget(request, ledgerId, { ...key, target_amount: "1.00000", notes: null }),
  ).rejects.toMatchObject({ kind: "contract" });
  await expect(patchMonthlyTarget(request, ledgerId, target, {})).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(
    patchMonthlyTarget(request, ledgerId, target, { ...key } as { notes?: string }),
  ).rejects.toMatchObject({ kind: "contract" });
  expect(calls).toHaveLength(count);
  response = { ...target, id: ledgerId };
  await expect(patchMonthlyTarget(request, ledgerId, target, { notes: "x" })).rejects.toMatchObject(
    { kind: "contract" },
  );
  response = { month: "2026-10", currency: "USD", target: null };
  await expect(loadMonthlyTarget(request, ledgerId, key)).rejects.toMatchObject({
    kind: "contract",
  });
  response = { ...target, month: "2026-10" };
  await expect(
    createMonthlyTarget(request, ledgerId, { ...key, target_amount: "0", notes: null }),
  ).rejects.toMatchObject({ kind: "contract" });
});
test("unknown and transport errors are uncertain and raw messages never become UI copy", () => {
  for (const error of [
    new ApiFailure("contract"),
    new ApiFailure("cancelled"),
    new ApiFailure("unavailable"),
    new ApiFailure("http", 409, "unknown"),
    new ApiFailure("http", 500, "internal_error"),
  ])
    expect(isDefiniteTargetRejection(error)).toBe(false);
  expect(isDefiniteTargetRejection(new ApiFailure("http", 409, "monthly_target_conflict"))).toBe(
    true,
  );
  const error = Object.assign(new ApiFailure("http", 422, "validation_error"), {
    message: "private payload",
  });
  expect(targetError(error)).not.toContain("private payload");
});
