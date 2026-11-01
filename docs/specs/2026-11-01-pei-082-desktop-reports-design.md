# PEI-082 Desktop reports

Extend `/reports`; keep the existing single-month cash-flow report and F5 motion.
URL state: `view=cash-flow|personal-spending`, `period=month|3|6|12`, `month=YYYY-MM`.
Ranges end in the selected month and include whole calendar months, ledger-local.
Default remains monthly cash flow. Invalid URL values fall back to safe defaults.

Reuse the fluid palette, system body type, rounded tabular figures, solid content
and glass controls. The newer approved fluid spec supersedes the older brief's
shell/type/motion directions. No new palette, chart dependency or page.
Layout: view switch → month/range controls → explicitly named report → detail.
Desktop puts category bars beside the detailed table; mobile stacks them and
keeps wide tables in labeled, keyboard-scrollable regions. Merchants use a list.
Charts label each series directly and have exact-value table/list equivalents.
Reuse MonthSwitcher, RollingMoney, BarList and the shared spring timings.

Cash flow shows inflows/outflows/net by month, paired bars, and separate transfers
labeled “not counted”. Single-month category cash flow remains available.
Personal spending shows gross/refunds/reimbursements/net, Unclassified, signed
over-adjusted net and the backend's unattributed reimbursement diagnostic.
Adjustments retain both dates and original/refund links. Pooled reimbursements
link to their group and lazily expose its paginated payment transaction links;
the latest payment date is never described as a one-to-one expense match.

API boundaries use strict schemas and exact money strings. No frontend totals,
attribution or ranking; only existing BigInt bar geometry and exact formatting.
Missing merchant read: add GET reports/merchants inside reports, sharing PEI-081
attribution, validation, viewer authorization and read-only repeatable-read IO.
Rank the top 20 per currency by signed net, deterministic ties; include unnamed
merchants. Aggregate in SQL; cap detail without changing financial attribution.
No migrations, writes, new dependencies, export, targets or custom date editor.

Proof: parser/URL/format/render/privacy unit tests; mocked desktop/mobile flows;
merchant Decimal, attribution, transfer, cap, isolation and bounded-query tests.
Run frontend checks and backend full suite only on the assigned DB/Redis.
Supervisor runs build/Playwright and writes Git; record exact commands and limits.
