import { ApiFailure, type ApiRequest } from "../../lib/api";
import { UUIDSchema } from "../transactions/contracts";
import {
  MonthStringSchema,
  MonthlyReportSchema,
  type MonthString,
  type MonthlyReport,
} from "./contracts";

export type ReportRequest = <T>(options: ApiRequest<T>) => Promise<T>;
export async function loadMonthlyReport(
  request: ReportRequest,
  ledgerId: string,
  month: MonthString,
  signal?: AbortSignal,
): Promise<MonthlyReport> {
  if (!UUIDSchema.safeParse(ledgerId).success || !MonthStringSchema.safeParse(month).success)
    throw new ApiFailure("contract");
  const report = await request({
    path: `/api/v1/ledgers/${ledgerId}/reports/monthly?month=${month}`,
    method: "GET",
    schema: MonthlyReportSchema,
    signal,
    cache: "no-store",
  });
  if (report.month !== month) throw new ApiFailure("contract");
  return report;
}
export function reportError(error: unknown): string {
  if (error instanceof ApiFailure) {
    if (error.status === 409 && error.code === "report_state_conflict")
      return "Stored transaction state requires correction.";
    if (error.status === 503 && error.code === "report_unavailable")
      return "Monthly report unavailable.";
    if (error.status === 422 && error.code === "validation_error")
      return "Invalid monthly report request.";
  }
  return "Monthly report could not be loaded.";
}
