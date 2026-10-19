import { expect, test } from "vitest";
import { MeResponseSchema } from "../../lib/me";

const ledger = {
  id: "00000000-0000-4000-8000-000000000001",
  name: "Personal",
  role: "owner",
  base_currency: "USD",
  timezone: "America/Chicago",
};
const me = {
  user: { id: "00000000-0000-4000-8000-000000000002", email: null, display_name: null },
  ledgers: [ledger],
};

test("nullable metadata and ordered distinct memberships pass", () => {
  const payload = {
    ...me,
    ledgers: [ledger, { ...ledger, id: "00000000-0000-4000-8000-000000000003", role: "viewer" }],
  };
  expect(MeResponseSchema.safeParse(payload).success).toBe(true);
  expect(MeResponseSchema.parse(payload)).toEqual(payload);
});

test.each([
  null,
  [],
  {},
  { ...me, user: { ...me.user, id: "bad" } },
  { ...me, user: { ...me.user, email: "x".repeat(321) } },
  { ...me, user: { ...me.user, display_name: "x".repeat(256) } },
  { ...me, user: { ...me.user, access_token: "private-sentinel" } },
  { ...me, refresh_token: "private-sentinel" },
  { ...me, ledgers: [] },
  { ...me, ledgers: [ledger, ledger] },
  ...[
    { id: "bad" },
    { role: "admin" },
    { name: "" },
    { name: "x".repeat(121) },
    { timezone: "" },
    { timezone: "x".repeat(65) },
    { base_currency: "usd" },
    { base_currency: "USDX" },
    { private: "private-sentinel" },
  ].map((value) => ({ ...me, ledgers: [{ ...ledger, ...value }] })),
])("rejects invalid or private payload (case %#)", (value) => {
  // Boolean assertions keep payload-bearing validation errors out of CI output.
  expect(MeResponseSchema.safeParse(value).success).toBe(false);
});
