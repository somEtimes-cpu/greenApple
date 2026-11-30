"""Supervisor-only smoke fixture for a NEW isolated database and object store."""

import hashlib
import io
import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

from app.models import (
    Category,
    EvidenceBundle,
    EvidenceFile,
    Ledger,
    LedgerMembership,
    Transaction,
    TransactionAllocation,
    TransactionEvidence,
    User,
)
from backup import storage
from PIL import Image
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session


def seed():
    if os.environ.get("GREENAPPLE_BACKUP_SYNTHETIC") != "1":
        raise ValueError("explicit_synthetic_environment_required")
    client, bucket = storage(), os.environ["S3_BUCKET"]
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with Session(engine) as session, session.begin():
            if (
                session.scalar(select(func.count()).select_from(User))
                or client.list_buckets()["Buckets"]
            ):
                raise ValueError("fresh_environment_required")
            user = User(id=uuid4(), auth_subject=f"backup-synthetic-{uuid4()}")
            ledger = Ledger(id=uuid4(), name="Synthetic backup drill", timezone="UTC")
            session.add_all([user, ledger])
            session.flush()
            session.add(
                LedgerMembership(ledger_id=ledger.id, user_id=user.id, role="owner")
            )
            category = Category(
                id=uuid4(),
                ledger_id=ledger.id,
                name="Unclassified",
                direction_scope="both",
                is_system=True,
            )
            transaction = Transaction(
                id=uuid4(),
                ledger_id=ledger.id,
                created_by_user_id=user.id,
                direction="outflow",
                transaction_kind="purchase",
                amount=Decimal("12.3400"),
                currency="USD",
                occurred_on=date(2026, 1, 1),
            )
            bundle = EvidenceBundle(
                id=uuid4(),
                ledger_id=ledger.id,
                created_by_user_id=user.id,
                source_type="upload",
            )
            session.add_all([category, transaction, bundle])
            session.flush()
            session.add(
                TransactionAllocation(
                    ledger_id=ledger.id,
                    transaction_id=transaction.id,
                    category_id=category.id,
                    amount=Decimal("12.3400"),
                    source="default_unclassified",
                )
            )
            session.add(
                TransactionEvidence(
                    ledger_id=ledger.id,
                    transaction_id=transaction.id,
                    evidence_bundle_id=bundle.id,
                )
            )
            options = {"Bucket": bucket}
            region = os.environ.get("S3_REGION", "us-east-1")
            if region != "us-east-1":
                options["CreateBucketConfiguration"] = {"LocationConstraint": region}
            client.create_bucket(**options)
            for order, variants in enumerate(
                [("original",), ("archival", "processing", "thumbnail")]
            ):
                row = EvidenceFile(
                    id=uuid4(),
                    ledger_id=ledger.id,
                    evidence_bundle_id=bundle.id,
                    file_order=order,
                    media_type="image/png",
                    byte_size_original=1,
                    sha256=hashlib.sha256(b"synthetic retired original").hexdigest(),
                )
                for index, variant in enumerate(variants):
                    body = io.BytesIO()
                    Image.new("RGB", (2, 2), color=(order * 100, index * 50, 80)).save(
                        body, format="PNG"
                    )
                    data = body.getvalue()
                    digest = hashlib.sha256(data).hexdigest()
                    prefix = f"ledgers/{ledger.id}/evidence/{bundle.id}"
                    segment = "thumb" if variant == "thumbnail" else variant
                    key = f"{prefix}/{segment}/{row.id}.png"
                    client.put_object(
                        Bucket=bucket,
                        Key=key,
                        Body=data,
                        ContentType="image/png",
                        Metadata={"sha256": digest},
                    )
                    setattr(row, f"{variant}_storage_key", key)
                    if variant == "original":
                        row.sha256, row.byte_size_original = digest, len(data)
                session.add(row)
    finally:
        engine.dispose()


if __name__ == "__main__":
    try:
        seed()
        print("PASS synthetic transactions=1 evidence_files=2 objects=4")
    except Exception:
        print("FAIL synthetic_fixture")
        raise SystemExit(1) from None
