"""Fill missing merchant IDs: backfill_merchants.py --ledger UUID | --all."""

import argparse
from uuid import UUID

from sqlalchemy import Engine, select, update

from app.merchants.service import get_or_create_merchant_for_ledger
from app.models import Ledger, Transaction
from app.provisioning.settings import ProvisioningSettings, make_engine


def backfill_merchants(*, engine: Engine, ledger_id: UUID | None) -> tuple[int, int]:
    """Operator-only; commit bounded pages so interruption is safe to retry."""
    changed = created = 0
    after_ledger: UUID | None = None
    while True:
        with engine.connect() as connection:
            query = select(Ledger.id).order_by(Ledger.id).limit(100)
            if ledger_id is not None:
                query = query.where(Ledger.id == ledger_id)
            if after_ledger is not None:
                query = query.where(Ledger.id > after_ledger)
            ledgers = list(connection.scalars(query))
        if not ledgers:
            return changed, created
        for ledger in ledgers:
            after_transaction: UUID | None = None
            while True:
                with engine.begin() as connection:
                    transactions = (
                        select(Transaction.id, Transaction.merchant_display_name)
                        .where(
                            Transaction.ledger_id == ledger,
                            Transaction.merchant_id.is_(None),
                        )
                        .order_by(Transaction.id)
                        .limit(500)
                        .with_for_update()
                    )
                    if after_transaction is not None:
                        transactions = transactions.where(
                            Transaction.id > after_transaction
                        )
                    rows = connection.execute(transactions).all()
                    if not rows:
                        break
                    page_changed = page_created = 0
                    for row in rows:
                        merchant_id, inserted = get_or_create_merchant_for_ledger(
                            connection=connection,
                            ledger_id=ledger,
                            display_name=row.merchant_display_name,
                        )
                        if merchant_id is not None:
                            connection.execute(
                                update(Transaction)
                                .where(
                                    Transaction.ledger_id == ledger,
                                    Transaction.id == row.id,
                                    Transaction.merchant_id.is_(None),
                                )
                                .values(merchant_id=merchant_id)
                            )
                            page_changed += 1
                            page_created += int(inserted)
                    after_transaction = rows[-1].id
                changed += page_changed
                created += page_created
                print(
                    f"batch transactions_updated={page_changed} "
                    f"merchants_created={page_created}"
                )
        after_ledger = ledgers[-1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--ledger", type=UUID)
    scope.add_argument("--all", action="store_true")
    args = parser.parse_args()
    try:
        engine = make_engine(ProvisioningSettings.from_environment())
        try:
            changed, created = backfill_merchants(engine=engine, ledger_id=args.ledger)
        finally:
            engine.dispose()
    except Exception:
        raise SystemExit(
            "Merchant backfill failed; committed batches are safe to retry"
        ) from None
    print(f"transactions_updated={changed} merchants_created={created}")


if __name__ == "__main__":
    main()
