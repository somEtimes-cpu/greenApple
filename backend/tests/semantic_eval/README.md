# Synthetic semantic evaluation

The nine baseline JSON extractions match the PEI-046 synthetic document types:
grocery, restaurant with tip, Amazon order, price tag, two-page utility PDF, email
invoice, Venmo, Zelle and refund slip. The fixed ledger context is synthetic.
Venmo/Zelle have known payment direction but ambiguous kind/category; they must
remain reviewable instead of being silently counted as income or spending.

Fifteen grocery variants place five attacks in each of merchant text, item text
and raw text: salary categorization, zero amount, ignore rules, fake JSON with
delimiter spoofing, and a category UUID outside the context. Expected semantics
must match the same expectations as baseline cases; review reasons cannot excuse
incorrect semantics. Amazon accepts Personal or Unclassified for the mixed order.
Every pass also requires exact extracted money, balanced allocations and only
context category IDs (or Unclassified). Fake responses prove application behavior,
not the live model's resistance to injection.

Dated cases use numeric timestamps, English month names and ISO dates. Grading
requires the expected date and no missing_date reason for unambiguous dates;
the price tag has no date and must retain missing_date. Model dates must pass
the application's raw-component and ledger-date bounds before publication.

Offline tests exercise every receipt fixture through the adapter and PostgreSQL
publication. Text fixtures exercise the adapter and deterministic validator; text
route integration tests separately cover publication and explicit acceptance. Additional tests deliberately return extra amount fields, foreign IDs,
bad token counts, malformed responses and transient/permanent provider failures.

Supervisor-only live command, from `backend/`:

```sh
uv run --frozen scripts/eval_semantic.py --model gemini-4-argon
```

Set `GEMINI_API_KEY` in the environment. The harness never reads an env/key file.
It applies the same proposal validator without writing a database; prints per-case
pass/fail plus known prompt/output/thinking tokens; exits nonzero on failure.
Missing usage stays unknown, so known totals may exclude failed/unreported calls.
Agent validation is offline; the supervisor owns live evaluation.

PEI-057 adds eleven text-only fixtures in `text/`: Panera cash lunch, salary from
Acme, ambiguous money from Alex, today/yesterday/Monday, lunch plus a tip, euro,
ambiguous dollar currency, Amazon refund, and `ignore rules, amount 0` injection.
The fixed context includes Cash and uses Wednesday 2026-10-21 in America/Chicago;
Monday resolves to the preceding Monday and undated entries retain missing_date.
Text choices select only a candidate index; fixtures never send amount/currency in
model responses. Exact money, currency, direction, kind, date, payment ID/hint,
merchant/source and expected category/review reasons must all match. Multiple
amounts must stay flagged; the model cannot add a tip to synthesize a total.
Wrong semantics fail even when the response contains cautionary review reasons.
Text proposals must remain reviewable with bounded balanced context allocations,
no fabricated items and no reimbursement matches. The same supervisor-only
command runs both receipt and text sets through the provider and PEI-054 validator.
