# Backend

## Backend layout

Feature packages live under `app/`:

- `categories/`: category contracts, CRUD and default-category seeding (`defaults.py`).
- `payment_methods/`: payment-method contracts and CRUD.
- `transactions/`: transaction CRUD, currency/cursors and allocation rules
  (`allocations.py`, `allocations_contracts.py`).
- `evidence/`: upload, media validation/derivatives, reads, ordering and processing state.
- `extraction/`: objective extraction contracts, OCR providers, persistence and overlap resolution.
- `proposals/`: proposal lifecycle, semantic providers/contracts, bounded interpretation
  context (`context.py`) and deterministic validation; these serve one proposal pipeline.
- `reports/`: monthly reporting contracts and queries.
- `monthly_targets/`: monthly-target contracts and CRUD.

Within a feature, `contracts.py` defines typed inputs/results, `service.py` owns
application operations, and `http.py` handles HTTP input, errors and serialization.
Specialized modules keep descriptive names; import them directly. Package
`__init__.py` files are empty, with no re-export barrels.

Shared `auth/`, `db/`, `http/`, `models/`, `storage/`, `jobs/`, `provisioning/` and
`data/` keep their existing roles; `main.py` wires the application and routers.
The persisted RQ entrypoint remains `app.jobs.evidence.preprocess_evidence`.
Media validation and derivatives launch `python -m app.evidence.media_worker`.
