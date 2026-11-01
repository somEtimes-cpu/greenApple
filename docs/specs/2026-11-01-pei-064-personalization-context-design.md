# PEI-064 — Personalization context integration (FULL)

1. Extend PEI-051's membership-rechecked read-only snapshot; no new API/schema/UI.
2. Resolve merchant hints with ADR-0026 normalization and a ledger-scoped SELECT.
3. Read exact descriptor mappings by ledger, merchant and SHA-256 index; verify
   the complete normalized key too (ADR-0027), never truncate identity keys.
4. Prompt memory: at most 20 mappings, 5 profile categories, 20 preferences;
   descriptors max 256 characters, concepts 64, category names 255. Omit overlong
   mappings from prompts; publication can still match their complete keys.
5. Candidate concepts are normalized contiguous word phrases (at most 64 chars),
   from at most 500 receipt descriptions or the existing 4,000-char text input;
   deduplicate descriptions; stop at 500 examined phrases. No semantic inference or new model call.
6. Preferences match candidate keys exactly, rank user before learned, mark source.
7. Reuse merchant_category_profile; add optional SQL top-N limiting with shares
   calculated across all matching categories. Expose category/name/share only.
8. Personal context has a 16,384-character JSON cap, enforced before transport;
   remove lowest-priority tail entries if needed. Existing request byte cap stays.
9. Gemini context categories/payment methods use fresh opaque UUID labels per
   request, mapped back in code; this preserves the strict UUID response schema.
   History and personal references use those same labels; unmapped IDs become null.
   Evidence provenance IDs are omitted from the transport projection only.
10. Prompt v4 treats memory as history to weigh and permits receipt contradictions.
    Text already has context; include available preferences/profile there, with
    no new merchant parser (its current null hint naturally gives no profile).
11. Before publication, extend PEI-063's single item/allocation application path:
    user rule > repeated exact mapping > learned concept rule > model choice.
    Mapping requires observation_count >= 2 and confidence >= Decimal('0.6667')
    (two agreeing confirmations under PEI-061); inactive/foreign targets cannot win.
12. Re-read rules/mappings at publication; merchant profile never overrides.
    Keep PEI-063 exact Decimal reconciliation/group limit and mandatory validator.
13. Record counts only in raw_model_output's application-owned envelope alongside
    the original response; normalized candidates and HTTP responses stay unchanged.
14. Readers/writers: context service, Gemini projection, evidence/text publication,
    preference applicator, offline fixtures/tests. No financial history is modified.
15. Forward/rollback: code-only; legacy raw JSON and envelope are opaque to readers,
    old/new normalized candidates remain compatible. No backfill/contraction.
16. Verify offline capturing transport, two-ledger isolation, caps/labels/order,
    reconciliation/version/count persistence; focused + full assigned-DB checks,
    Ruff/format/mypy and independent security/code review. Supervisor owns live eval.
