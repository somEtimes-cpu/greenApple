from datetime import date
from decimal import Decimal
from uuid import uuid4

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migration_config
from sqlalchemy import Engine, MetaData, Table, insert, inspect, select
from sqlalchemy.orm import Session
from test_categories_postgres import owner
from test_payment_method_schema_postgres import inventory, owned_database

from alembic import command
from app.db.base import Base
from app.models import (
    AuditEvent,
    Category,
    EvidenceBundle,
    MonthlyTarget,
    PaymentMethod,
    Transaction,
    TransactionAllocation,
)


def test_evidence_migration_preserves_populated_predecessor(
    postgres_engine: Engine,
) -> None:
    with owned_database(postgres_engine) as engine:
        config = migration_config(engine)
        command.upgrade(config, "20261016_0007")
        with Session(engine) as session, session.begin():
            user_id, ledger_id = owner(session)
            category = Category(
                ledger_id=ledger_id, name="Fictional", direction_scope="both"
            )
            payment = PaymentMethod(ledger_id=ledger_id, type="cash")
            session.add_all([category, payment])
            session.flush()
            transaction = dict(
                ledger_id=ledger_id,
                created_by_user_id=user_id,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("12.3400"),
                currency="USD",
                occurred_on=date(2026, 10, 1),
                payment_method_id=payment.id,
            )
            transaction_id = session.scalar(
                insert(Transaction).values(**transaction).returning(Transaction.id)
            )
            session.add_all(
                [
                    TransactionAllocation(
                        ledger_id=ledger_id,
                        transaction_id=transaction_id,
                        category_id=category.id,
                        amount=Decimal("12.3400"),
                        source="user",
                    ),
                    MonthlyTarget(
                        ledger_id=ledger_id,
                        month=date(2026, 10, 1),
                        currency="USD",
                        target_amount=Decimal("100.0000"),
                    ),
                    AuditEvent(
                        ledger_id=ledger_id,
                        user_id=user_id,
                        event_type="transaction.created",
                        resource_type="transaction",
                        resource_id=transaction_id,
                        request_id="fictional-evidence-migration",
                    ),
                ]
            )
        names = sorted(set(inspect(engine).get_table_names()) - {"alembic_version"})
        prior = MetaData()
        prior.reflect(bind=engine, only=names)

        def rows() -> list[list[object]]:
            with engine.connect() as connection:
                return [
                    list(
                        connection.execute(
                            select(prior.tables[name]).order_by(
                                *prior.tables[name].primary_key
                            )
                        )
                    )
                    for name in names
                ]

        before_rows, before_schema = rows(), inventory(engine)
        assert len(before_rows) == 9 and all(before_rows)
        command.upgrade(config, "20261018_0008")
        assert rows() == before_rows
        legacy_file = Table("evidence_files", MetaData(), autoload_with=engine)
        after_schema = inventory(engine)
        assert all(item in after_schema for item in before_schema)
        expected = MetaData()
        for table in Base.metadata.tables.values():
            table.to_metadata(expected)
        # Revision 0026 permits erased actors; 0008 must still require attribution.
        for name in ("transactions", "evidence_bundles"):
            expected.tables[name].c.created_by_user_id.nullable = False
        with engine.connect() as connection:
            assert (
                compare_metadata(
                    MigrationContext.configure(
                        connection,
                        opts={
                            "include_object": lambda obj,
                            name,
                            kind,
                            reflected,
                            compared: name
                            not in {
                                "transaction_evidence",
                                "document_extractions",
                                "transaction_proposals",
                                "decision_shadow_results",
                                "correction_events",
                                "merchants",
                                "merchant_item_mappings",
                                "user_category_preferences",
                                "transaction_items",
                                "transaction_item_sources",
                                "transaction_relations",
                                "reimbursement_groups",
                                "reimbursement_expenses",
                                "reimbursement_payments",
                                "suggestion_dismissals",
                                "deletion_tombstones",
                                "evidence_deletions",
                                "mfa_required",
                                "submitted_at",
                                "merchant_id",
                                "fk_transactions_ledger_merchant",
                                "ix_transactions_ledger_merchant",
                                "preprocessing_failure_code",
                                "image_storage_key",
                                "preview_storage_key",
                                "byte_size_image",
                                "ck_evidence_files_image_with_preview",
                                "ck_evidence_files_byte_size_image_nonnegative",
                                "processing_run_id",
                                "created_from_proposal_id",
                                "uq_transactions_created_from_proposal",
                                "fk_transactions_ledger_proposal",
                            }
                        },
                    ),
                    expected,
                )
                == []
            )
            assert list(connection.execute(select(EvidenceBundle.id))) == []
            assert list(connection.execute(select(legacy_file))) == []
        with Session(engine) as session, session.begin():
            parent_id = uuid4()
            session.execute(
                insert(EvidenceBundle).values(
                    id=parent_id,
                    ledger_id=ledger_id,
                    created_by_user_id=user_id,
                    source_type="pdf",
                )
            )
            session.execute(
                insert(legacy_file).values(
                    id=uuid4(),
                    ledger_id=ledger_id,
                    evidence_bundle_id=parent_id,
                    file_order=0,
                    media_type="application/pdf",
                    sha256="0" * 64,
                    byte_size_original=50,
                    original_storage_key="fictional/private/original.pdf",
                )
            )
        command.downgrade(config, "20261016_0007")
        assert rows() == before_rows and inventory(engine) == before_schema
        command.upgrade(config, "20261018_0008")
        command.upgrade(
            config, "20261018_0008"
        )  # Retrying an applied revision is a no-op.
        assert rows() == before_rows and inventory(engine) == after_schema
        with engine.connect() as connection:
            assert list(connection.execute(select(EvidenceBundle.id))) == []
            assert list(connection.execute(select(legacy_file))) == []
