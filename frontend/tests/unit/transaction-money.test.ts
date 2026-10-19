import { expect, test, vi } from "vitest";
import {
  allocationBalance,
  formatMoneyUnits,
  parseDraftMoney,
  parseWireMoney,
} from "../../features/transactions/money";

test.each(["", "."])("keeps incomplete input distinct from zero (case %#)", (raw) => {
  expect(parseDraftMoney(raw).tag === "incomplete").toBe(true);
});
test.each([
  [".5", "0.5000"],
  ["00012.30", "12.3000"],
  ["12.", "12.0000"],
  ["12", "12.0000"],
  ["0.0001", "0.0001"],
  ["0", "0.0000"],
  ["999999999999999.9999", "999999999999999.9999"],
])("normalizes exact draft input (case %#)", (raw, canonical) => {
  const parsed = parseDraftMoney(raw);
  expect(parsed.tag === "valid" && parsed.canonical === canonical).toBe(true);
  expect(parsed.tag === "valid" && formatMoneyUnits(parsed.units) === canonical).toBe(true);
});
test.each([
  "1000000000000000",
  "1.00000",
  "1.00001",
  " 1",
  "1 ",
  "-0",
  "+1",
  "-1",
  "1,000",
  "1e2",
  "１",
  "$1",
  "1..0",
  "0".repeat(33),
  "0001000000000000000",
  "1\n",
])("rejects invalid draft without rounding (case %#)", (raw) => {
  expect(parseDraftMoney(raw).tag === "invalid").toBe(true);
});
test.each([
  ".5000",
  "01.0000",
  "1",
  "1.0",
  "1.00000",
  "1.0000\n",
  "-0.0000",
  "1000000000000000.0000",
])("rejects noncanonical wire money (case %#)", (raw) => {
  expect(parseWireMoney(raw) === null).toBe(true);
});
test("uses integer arithmetic beyond safe Number range and exact one-unit remainder", () => {
  const first = parseWireMoney("0.1000")!;
  const second = parseWireMoney("0.2000")!;
  expect(formatMoneyUnits(first + second) === "0.3000").toBe(true);
  expect(formatMoneyUnits(parseWireMoney("999999999999999.9999")!) === "999999999999999.9999").toBe(
    true,
  );
  expect(allocationBalance("0.3001", ["0.1000", "0.2000"])).toEqual({
    tag: "remaining",
    allocated: "0.3000",
    difference: "0.0001",
  });
  expect(allocationBalance("0.2999", ["0.1000", "0.2000"])).toEqual({
    tag: "over",
    allocated: "0.3000",
    difference: "0.0001",
  });
  expect(allocationBalance("0.3000", ["0.1000", "0.2000"]).tag === "balanced").toBe(true);
  expect(allocationBalance("0", []).tag === "balanced").toBe(true);
  expect(allocationBalance("1", ["."]).tag === "incomplete").toBe(true);
  expect(
    allocationBalance(
      "1",
      Array.from({ length: 100 }, () => "0.01"),
    ).tag === "balanced",
  ).toBe(true);
});

test("missing BigInt never evaluates money with Number or crashes module import", async () => {
  const exactUnit = parseWireMoney("1.0000")!;
  vi.stubGlobal("BigInt", undefined);
  vi.resetModules();
  try {
    const unsupported = await import("../../features/transactions/money");
    expect(
      unsupported.parseWireMoney("1.0000") === null &&
        unsupported.allocationBalance("1", []).tag === "incomplete",
    ).toBe(true);
    expect(() => unsupported.formatMoneyUnits(exactUnit)).toThrow("money_unsupported");
  } finally {
    vi.unstubAllGlobals();
    vi.resetModules();
  }
});
