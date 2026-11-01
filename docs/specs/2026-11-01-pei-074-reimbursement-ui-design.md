# PEI-074 Claims UI — light-plus design

- Scope: claim list/detail/edit, member pickers, transaction entry point, navigation,
  strict API boundaries, approved backend list read field and validation record.
- Reuse the fluid shell, NavigationLink/useNavigationTransition, Sheet, Field,
  MoneyInput, Money, Chip and existing authenticated request/workspace scope.
- Desktop adds Claims after Reports in the current top navigation; mobile keeps
  four tabs and adds Claims beside Targets in Account. No sidebar restoration.
- `/reimbursements` defaults to active statuses (open/submitted/partial/reimbursed).
  Fetch one bounded page per active status; explicit per-status pagination.
- `/reimbursements/[id]` presents server figures, metadata, paged expenses/payments,
  inline member edits/removal and lifecycle actions. Writes replace returned totals.
- Money stays decimal text; never calculate sums, balances, caps or derived status.
  Null figures display an em dash; list/detail require the server difference field.
- Approved read-field addition: move detail difference into the shared summary
  builder (Decimal, four places); reuse the existing list query with no N+1 reads.
- Create/edit uses name, description, date range and ledger-default currency.
  Currency edits only appear for open, empty claims. Metadata remains editable.
- Submission optionally overrides submitted amount; approval updates use the
  API status/metadata contracts. Close/cancel are terminal; delete only if empty.
- Cancelled members may be removed but not added/updated; closed members remain
  correctable. Voided members remain visible but cannot be PUT.
- Add-expense/payment sheets reuse bounded history reads with date/direction
  filters. Merchant search is explicitly within the current page: history has no
  server merchant-search filter. Next-page navigation never loads full history.
- Transaction detail offers optional Add to claim for confirmed transactions,
  selecting an open same-currency claim or creating one. Capture stays unchanged.
- Key private subtrees by workspace epoch/user/ledger; abort and fence requests on
  scope change/unmount. Viewer controls are read-only; server auth stays authoritative.
- Serialize writes, retain drafts on rejection, show stable accessible error copy.
  Uncertain writes require reading saved state before retry; never auto-replay.
- Sheets reuse native-modal focus trapping/restoration and reduced-motion tokens.
- Proof: boundary/error/lifecycle/figures/rendering/scope unit tests; mocked desktop
  and mobile Playwright lifecycle + transaction entry specs, authored but not run.
- Run frontend gates and backend lint/types/focused/full tests on assigned resources.
  No frontend builds, browsers, live calls, secret reads, migrations or git writes.
