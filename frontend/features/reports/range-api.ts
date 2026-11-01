import { ApiFailure } from "../../lib/api";
import { UUIDSchema } from "../transactions/contracts";
import { type ReportRequest } from "./api";
import {
  CashFlowSchema,
  PersonalSpendingSchema,
  MerchantSpendingSchema,
  reportDates,
  type ReportSelection,
} from "./range-contracts";

export async function loadRangeReport(
  request: ReportRequest,
  ledger: string,
  selection: ReportSelection,
  signal: AbortSignal,
) {
  if (!UUIDSchema.safeParse(ledger).success) throw new ApiFailure("contract");
  const dates = reportDates(selection.month, selection.period);
  const query = new URLSearchParams(dates);
  const path = `/api/v1/ledgers/${ledger}/reports`;
  const options = { method: "GET" as const, cache: "no-store" as const, signal };
  const checkDates = <T extends typeof dates>(result: T): T => {
    if (result.date_from !== dates.date_from || result.date_to !== dates.date_to)
      throw new ApiFailure("contract");
    return result;
  };
  if (selection.view === "cash-flow") {
    const cash = checkDates(
      await request({ ...options, path: `${path}/cash-flow?${query}`, schema: CashFlowSchema }),
    );
    return { view: "cash-flow" as const, cash };
  }
  const [spending, merchants] = await Promise.all([
    request({
      ...options,
      path: `${path}/personal-spending?${query}`,
      schema: PersonalSpendingSchema,
    }),
    request({ ...options, path: `${path}/merchants?${query}`, schema: MerchantSpendingSchema }),
  ]);
  return {
    view: "personal-spending" as const,
    spending: checkDates(spending),
    merchants: checkDates(merchants),
  };
}
