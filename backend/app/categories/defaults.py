from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Category, Ledger, LedgerMembership
from app.provisioning import ProvisioningStateConflict

DEFAULT_CATEGORIES: tuple[tuple[str, str, bool, int], ...] = (
    ("Unclassified", "both", True, 0),
    ("Food", "outflow", False, 10),
    ("Grocery", "outflow", False, 20),
    ("Gifts", "outflow", False, 30),
    ("Health/Medical", "outflow", False, 40),
    ("Home", "outflow", False, 50),
    ("Transportation", "outflow", False, 60),
    ("Personal", "outflow", False, 70),
    ("Investment", "outflow", False, 80),
    ("Utilities", "outflow", False, 90),
    ("Travel", "outflow", False, 100),
    ("Insurance", "outflow", False, 110),
    ("Subscription", "outflow", False, 120),
    ("Rent", "outflow", False, 130),
    ("Other", "outflow", False, 140),
    ("Paycheck", "inflow", False, 150),
    ("Bonus", "inflow", False, 160),
    ("Interest", "inflow", False, 170),
    ("Reimbursement", "inflow", False, 180),
    ("Refund", "inflow", False, 190),
    ("Other Income", "inflow", False, 200),
)
SYSTEM_FALLBACK = next(row for row in DEFAULT_CATEGORIES if row[2])


def _owner_ledger(
    *, session: Session, user_id: UUID, ledger_id: UUID, lock: bool
) -> None:
    statement = select(Ledger.id).where(
        Ledger.id == ledger_id,
        select(LedgerMembership.ledger_id)
        .where(
            LedgerMembership.ledger_id == Ledger.id,
            LedgerMembership.user_id == user_id,
            LedgerMembership.role == "owner",
        )
        .exists(),
    )
    if lock:
        statement = statement.with_for_update(of=Ledger)
    if session.scalar(statement) is None:
        raise ProvisioningStateConflict


def _check(*, session: Session, ledger_id: UUID) -> None:
    rows = {
        name: (scope, system, active)
        for name, scope, system, active in session.execute(
            select(
                func.lower(Category.name),
                Category.direction_scope,
                Category.is_system,
                Category.is_active,
            ).where(Category.ledger_id == ledger_id)
        )
    }
    for name, scope, system, _ in DEFAULT_CATEGORIES:
        existing = rows.get(name.lower())
        if (
            existing is None
            or existing[:2] != (scope, system)
            or (system and not existing[2])
        ):
            raise ProvisioningStateConflict


def check_default_categories(
    *, session: Session, user_id: UUID, ledger_id: UUID
) -> None:
    _owner_ledger(session=session, user_id=user_id, ledger_id=ledger_id, lock=False)
    _check(session=session, ledger_id=ledger_id)


def check_system_fallback_category(
    *, session: Session, user_id: UUID, ledger_id: UUID
) -> None:
    """Check the fallback in an established owner graph, without repairing it."""
    _owner_ledger(session=session, user_id=user_id, ledger_id=ledger_id, lock=False)
    name, scope, system, _ = SYSTEM_FALLBACK
    row = session.execute(
        select(Category.direction_scope, Category.is_system, Category.is_active).where(
            Category.ledger_id == ledger_id, func.lower(Category.name) == name.lower()
        )
    ).one_or_none()
    if row is None or tuple(row) != (scope, system, True):
        raise ProvisioningStateConflict


def seed_default_categories(*, session: Session, user_id: UUID, ledger_id: UUID) -> int:
    _owner_ledger(session=session, user_id=user_id, ledger_id=ledger_id, lock=True)
    inserted = list(
        session.scalars(
            insert(Category)
            .values(
                [
                    {
                        "id": uuid4(),
                        "ledger_id": ledger_id,
                        "name": name,
                        "direction_scope": scope,
                        "is_system": system,
                        "is_active": True,
                        "sort_order": order,
                    }
                    for name, scope, system, order in DEFAULT_CATEGORIES
                ]
            )
            .on_conflict_do_nothing(
                index_elements=[Category.ledger_id, func.lower(Category.name)]
            )
            .returning(Category.id)
        )
    )
    _check(session=session, ledger_id=ledger_id)
    return len(inserted)
