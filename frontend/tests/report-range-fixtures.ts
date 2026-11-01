import type {
  CashFlow,
  MerchantSpending,
  PersonalSpending,
} from "../features/reports/range-contracts";
export const reportIds = {
  travel: "00000000-0000-4000-8000-000000000011",
  unclassified: "00000000-0000-4000-8000-000000000012",
  original: "00000000-0000-4000-8000-000000000021",
  refund: "00000000-0000-4000-8000-000000000022",
  relation: "00000000-0000-4000-8000-000000000023",
  group: "00000000-0000-4000-8000-000000000024",
};
const cashTotals = {
  inflows: "1000.1234",
  outflows: "400.0001",
  net: "600.1233",
  transfers_in: "25.1250",
  transfers_out: "25.1250",
};
const travel = {
  gross: "350.0000",
  refunds: "50.0000",
  reimbursements: "100.0000",
  net: "200.0000",
  over_adjusted: false,
};
const unclassified = {
  gross: "50.0001",
  refunds: "0.0000",
  reimbursements: "0.0000",
  net: "50.0001",
  over_adjusted: false,
};
export function rangeFixtures(date_from = "2026-09-01", date_to = "2026-09-30") {
  const dates = { date_from, date_to };
  const cash: CashFlow = {
    ...dates,
    currencies: [
      { ...cashTotals, currency: "USD", months: [{ ...cashTotals, month: date_to.slice(0, 7) }] },
    ],
  };
  const spending: PersonalSpending = {
    ...dates,
    currencies: [
      {
        currency: "USD",
        gross: "400.0001",
        refunds: "50.0000",
        reimbursements: "100.0000",
        net: "250.0001",
        over_adjusted: false,
        unattributed_reimbursement: "3.0000",
        categories: [
          { ...travel, category_id: reportIds.travel, name: "Travel", is_unclassified: false },
          {
            ...unclassified,
            category_id: reportIds.unclassified,
            name: "Unclassified",
            is_unclassified: true,
          },
        ],
      },
    ],
    adjustments: [
      {
        original_transaction_id: reportIds.original,
        original_date: "2026-09-15",
        currency: "USD",
        amount: "50.0000",
        relation_id: reportIds.relation,
        group_id: null,
        counterpart_transaction_id: reportIds.refund,
        counterpart_date: "2026-10-02",
      },
      {
        original_transaction_id: reportIds.original,
        original_date: "2026-09-15",
        currency: "USD",
        amount: "100.0000",
        relation_id: null,
        group_id: reportIds.group,
        counterpart_transaction_id: null,
        counterpart_date: "2026-10-03",
      },
    ],
    truncated: false,
  };
  const merchants: MerchantSpending = {
    ...dates,
    currencies: [
      {
        currency: "USD",
        truncated: false,
        merchants: [
          { ...travel, merchant_id: reportIds.travel, name: "Rail company" },
          { ...unclassified, merchant_id: null, name: "Unknown merchant" },
        ],
      },
    ],
  };
  return { cash, spending, merchants };
}
