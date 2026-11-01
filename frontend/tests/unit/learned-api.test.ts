import { expect, test, vi } from "vitest";
import type { ResourceRequest } from "../../features/transactions/api";
import type { ApiRequest } from "../../lib/api";
import {
  deleteLearned,
  getProfile,
  listMappings,
  listMerchants,
  listRules,
  saveRule,
} from "../../features/learned/api";
import {
  MappingPageSchema,
  ProfileSchema,
  RuleInputSchema,
} from "../../features/learned/contracts";
import { sharePercent } from "../../components/ui/bar-list";
import {
  categoryId,
  ledgerId,
  mapping,
  mappingId,
  merchantId,
  profile,
  rule,
  ruleId,
} from "../learned-fixtures";

function request(value: unknown) {
  const mock = vi.fn(async <T>(options: ApiRequest<T>): Promise<T> => {
    void options;
    return value as T;
  });
  return mock as typeof mock & ResourceRequest;
}

test("UUID paths, bounded cursors, search encoding and no-store reads", async () => {
  const rules = request({ preferences: [rule()], next_after: ruleId });
  await listRules(rules, ledgerId, ruleId);
  expect(rules.mock.calls[0][0]).toMatchObject({
    path: `/api/v1/ledgers/${ledgerId}/category-preferences?limit=20&after=${ruleId}`,
    cache: "no-store",
  });
  const mappings = request({ items: [mapping()], next_cursor: null });
  await listMappings(mappings, ledgerId, mappingId, merchantId);
  expect(mappings.mock.calls[0][0].path).toContain(`merchant_id=${merchantId}`);
  const merchants = request({ items: [], next_cursor: null });
  await listMerchants(merchants, ledgerId, "%_ & coffee");
  expect(
    new URL(merchants.mock.calls[0][0].path, "https://synthetic.invalid").searchParams.get("query"),
  ).toBe("%_ & coffee");
  await expect(listRules(rules, "../foreign")).rejects.toMatchObject({ kind: "contract" });
  await expect(listMappings(mappings, ledgerId, "bad")).rejects.toMatchObject({ kind: "contract" });
  expect(rules).toHaveBeenCalledTimes(1);
});
test("write contracts reject malformed input and wrong returned identity/category", async () => {
  const save = request(rule({ source: "user", confidence: "1.0000" }));
  const input = { concept_key: "skincare", preferred_category_id: categoryId };
  await saveRule(save, ledgerId, input, ruleId);
  expect(save.mock.calls[0][0]).toMatchObject({ method: "PATCH", json: input });
  await expect(saveRule(save, ledgerId, { ...input, concept_key: "\u0000" })).rejects.toMatchObject(
    { kind: "contract" },
  );
  await expect(saveRule(request(rule()), ledgerId, input)).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(saveRule(save, ledgerId, input, mappingId)).rejects.toMatchObject({
    kind: "contract",
  });
  expect(RuleInputSchema.safeParse({ ...input, ledger_id: ledgerId }).success).toBe(false);
  for (const kind of ["rule", "mapping"] as const) {
    const remove = request(undefined);
    await deleteLearned(remove, ledgerId, kind, ruleId);
    expect(remove.mock.calls[0][0]).toMatchObject({ method: "DELETE", cache: "no-store" });
  }
});
test("response boundaries enforce server decimal shares, page size and requested merchant", async () => {
  for (const share of [0.5, "1.00000001", "-0.10000000", "NaN", "0.5"]) {
    expect(
      ProfileSchema.safeParse({ ...profile(), categories: [{ ...profile().categories[0], share }] })
        .success,
    ).toBe(false);
  }
  expect(
    MappingPageSchema.safeParse({ items: Array(101).fill(mapping()), next_cursor: null }).success,
  ).toBe(false);
  await expect(getProfile(request(profile()), ledgerId, mappingId)).rejects.toMatchObject({
    kind: "contract",
  });
  await expect(
    listMappings(
      request({ items: [mapping()], next_cursor: null }),
      ledgerId,
      undefined,
      mappingId,
    ),
  ).rejects.toMatchObject({ kind: "contract" });
});
test.each([
  ["0.00000000", "0%"],
  ["1.00000000", "100%"],
  ["0.66666667", "66.666667%"],
  ["0.00000001", "0.000001%"],
])("share text remains exact: %s", (value, expected) => {
  expect(sharePercent(value)).toBe(expected);
});
