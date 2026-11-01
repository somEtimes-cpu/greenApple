"""Authorized personalization management, separate from financial write paths."""

from datetime import UTC, datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.auth.ledger import LedgerAccess, require_minimum_role
from app.db.transaction import db_transaction
from app.merchants.contracts import (
    CategoryProfile,
    MappingPage,
    MappingQuery,
    MappingResponse,
    MerchantPage,
    MerchantQuery,
    MerchantResponse,
    ProfileCategory,
)
from app.merchants.stats import MerchantNotFound, merchant_category_profile
from app.models import AuditEvent, Category, Ledger, Merchant, Transaction
from app.models import MerchantItemMapping as Mapping


class MerchantUnavailable(Exception):
    pass


def list_mappings(
    *, session: Session, access: LedgerAccess, query: MappingQuery
) -> MappingPage:
    require_minimum_role(access=access, minimum_role="viewer")
    with db_transaction(
        session=session,
        isolation="REPEATABLE READ",
        read_only=True,
        unavailable=MerchantUnavailable,
    ) as connection:
        if (
            query.merchant_id is not None
            and connection.scalar(
                select(Merchant.id).where(
                    Merchant.ledger_id == access.ledger_id,
                    Merchant.id == query.merchant_id,
                )
            )
            is None
        ):
            raise MerchantNotFound
        statement = (
            select(
                Mapping.id,
                Mapping.merchant_id,
                Merchant.canonical_name.label("merchant_name"),
                func.coalesce(
                    Mapping.raw_descriptor_example, Mapping.normalized_descriptor_key
                ).label("descriptor_example"),
                Mapping.preferred_category_id,
                Category.name.label("category_name"),
                Mapping.observation_count,
                Mapping.correction_count,
                Mapping.confidence,
                Mapping.last_seen_at,
            )
            .join(
                Merchant,
                (Merchant.id == Mapping.merchant_id)
                & (Merchant.ledger_id == Mapping.ledger_id),
            )
            .outerjoin(
                Category,
                (Category.id == Mapping.preferred_category_id)
                & (Category.ledger_id == Mapping.ledger_id),
            )
            .where(Mapping.ledger_id == access.ledger_id)
        )
        if query.merchant_id is not None:
            statement = statement.where(Mapping.merchant_id == query.merchant_id)
        if query.cursor is not None:
            statement = statement.where(Mapping.id > query.cursor)
        rows = list(
            connection.execute(
                statement.order_by(Mapping.id).limit(query.limit + 1)
            ).mappings()
        )
        return MappingPage(
            items=[MappingResponse.model_validate(row) for row in rows[: query.limit]],
            next_cursor=rows[query.limit - 1]["id"]
            if len(rows) > query.limit
            else None,
        )


def delete_mapping(*, session: Session, access: LedgerAccess, mapping_id: UUID) -> None:
    require_minimum_role(access=access, minimum_role="editor")
    with db_transaction(
        session=session,
        isolation="READ COMMITTED",
        read_only=False,
        unavailable=MerchantUnavailable,
    ) as connection:
        merchant_id = connection.scalar(
            select(Mapping.merchant_id).where(
                Mapping.ledger_id == access.ledger_id,
                Mapping.id == mapping_id,
            )
        )
        if merchant_id is None:
            raise MerchantNotFound
        # Share the learner's lock so an in-flight update cannot resurrect this row.
        connection.execute(
            select(Merchant.id)
            .where(
                Merchant.ledger_id == access.ledger_id,
                Merchant.id == merchant_id,
            )
            .with_for_update(key_share=True)
        ).scalar_one()
        removed = connection.scalar(
            delete(Mapping)
            .where(
                Mapping.ledger_id == access.ledger_id,
                Mapping.id == mapping_id,
            )
            .returning(Mapping.id)
        )
        if removed is None:
            raise MerchantNotFound
        connection.execute(
            insert(AuditEvent).values(
                id=uuid4(),
                ledger_id=access.ledger_id,
                user_id=access.user_id,
                event_type="merchant_item_mapping.deleted",
                resource_type="merchant_item_mapping",
                resource_id=mapping_id,
                request_id=str(uuid4()),
                metadata_json=None,
            )
        )


def list_merchants(
    *, session: Session, access: LedgerAccess, query: MerchantQuery
) -> MerchantPage:
    require_minimum_role(access=access, minimum_role="viewer")
    with db_transaction(
        session=session,
        isolation="REPEATABLE READ",
        read_only=True,
        unavailable=MerchantUnavailable,
    ) as connection:
        statement = select(Merchant.id, Merchant.canonical_name).where(
            Merchant.ledger_id == access.ledger_id
        )
        if query.query.strip():
            statement = statement.where(
                Merchant.canonical_name.icontains(query.query.strip(), autoescape=True)
            )
        if query.cursor is not None:
            statement = statement.where(Merchant.id > query.cursor)
        rows = list(
            connection.execute(statement.order_by(Merchant.id).limit(query.limit + 1))
        )
        page = rows[: query.limit]
        counts = (
            dict(
                connection.execute(
                    select(Transaction.merchant_id, func.count())
                    .where(
                        Transaction.ledger_id == access.ledger_id,
                        Transaction.merchant_id.in_([row.id for row in page]),
                        Transaction.status == "confirmed",
                        Transaction.transaction_kind != "transfer",
                    )
                    .group_by(Transaction.merchant_id)
                )
                .tuples()
                .all()
            )
            if page
            else {}
        )
        return MerchantPage(
            items=[
                MerchantResponse(
                    id=row.id,
                    name=row.canonical_name,
                    transaction_count=counts.get(row.id, 0),
                )
                for row in page
            ],
            next_cursor=page[-1].id if len(rows) > query.limit else None,
        )


def category_profile(
    *, session: Session, access: LedgerAccess, merchant_id: UUID
) -> CategoryProfile:
    require_minimum_role(access=access, minimum_role="viewer")
    with db_transaction(
        session=session,
        isolation="REPEATABLE READ",
        read_only=True,
        unavailable=MerchantUnavailable,
    ) as connection:
        merchant = connection.execute(
            select(Merchant.canonical_name, Ledger.timezone)
            .join(
                Ledger,
                Ledger.id == Merchant.ledger_id,
            )
            .where(Merchant.ledger_id == access.ledger_id, Merchant.id == merchant_id)
        ).one_or_none()
        if merchant is None:
            raise MerchantNotFound
        as_of = datetime.now(UTC).astimezone(ZoneInfo(merchant.timezone)).date()
        profile = merchant_category_profile(
            access, merchant_id, as_of, connection=connection, limit=500
        )
        names = (
            dict(
                connection.execute(
                    select(Category.id, Category.name).where(
                        Category.ledger_id == access.ledger_id,
                        Category.id.in_([row.category_id for row in profile]),
                    )
                )
                .tuples()
                .all()
            )
            if profile
            else {}
        )
        return CategoryProfile(
            merchant_id=merchant_id,
            merchant_name=merchant.canonical_name,
            as_of=as_of,
            categories=[
                ProfileCategory(
                    category_id=row.category_id,
                    category_name=names[row.category_id],
                    transaction_count=row.transaction_count,
                    share=row.share,
                )
                for row in profile
            ],
        )
