"""Read-only, ledger-scoped operator metrics; no user-facing endpoint."""

import json
from dataclasses import dataclass, field
from decimal import Decimal, localcontext
from uuid import UUID

from sqlalchemy import Engine, func, select

from app.categories.defaults import SYSTEM_FALLBACK
from app.models import (
    Category,
    DecisionShadowResult,
    Transaction,
    TransactionAllocation,
    TransactionProposal,
    TransactionStatus,
)
from app.proposals.semantic_contracts import SemanticProposal

BUCKETS = ("0–0.5", "0.5–0.8", "0.8–0.95", "0.95–1")


@dataclass
class Accuracy:
    count: int = 0
    correct: int = 0

    def add(self, matches: bool) -> None:
        self.count += 1
        self.correct += int(matches)

    def ratio(self) -> str:
        if not self.count:
            return "n/a"
        with localcontext() as context:
            context.prec = 50
            return f"{Decimal(self.correct) / Decimal(self.count):.4f}"


@dataclass
class ShadowReport:
    statuses: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(("ok", "skipped", "failed"), 0)
    )
    buckets: list[Accuracy] = field(
        default_factory=lambda: [Accuracy() for _ in BUCKETS]
    )
    argon: Accuracy = field(default_factory=Accuracy)
    paired_decision: Accuracy = field(default_factory=Accuracy)
    agreement: Accuracy = field(default_factory=Accuracy)
    excluded_baseline: int = 0
    unlabeled: int = 0
    truncated: int = 0
    cost: Decimal = Decimal(0)
    unknown_cost: int = 0

    def render(self) -> str:
        lines = ["Decision-1 confidence  count  correct  accuracy"]
        for label, bucket in zip(BUCKETS, self.buckets, strict=True):
            lines.append(
                f"{label:21} {bucket.count:5} {bucket.correct:8} {bucket.ratio()}"
            )
        lines.extend(
            (
                f"Argon paired: count={self.argon.count} accuracy={self.argon.ratio()} "
                f"decision_accuracy={self.paired_decision.ratio()} "
                f"agreement={self.agreement.ratio()}",
                f"Baseline excluded={self.excluded_baseline} "
                f"unlabeled_ok={self.unlabeled}",
                " ".join(f"{key}={value}" for key, value in self.statuses.items())
                + f" truncated={self.truncated}",
                f"Total known cost={self.cost:f} unknown_cost={self.unknown_cost}",
            )
        )
        return "\n".join(lines)


def decision_report(*, engine: Engine, ledger_id: UUID) -> ShadowReport:
    """Database credentials grant operator access; --ledger scopes every join."""
    shadow, proposal = DecisionShadowResult, TransactionProposal
    allocation, transaction = TransactionAllocation, Transaction
    ranked = (
        select(
            allocation.transaction_id,
            allocation.category_id,
            func.row_number()
            .over(
                partition_by=allocation.transaction_id,
                order_by=(allocation.amount.desc(), allocation.category_id),
            )
            .label("rank"),
        )
        .where(allocation.ledger_id == ledger_id)
        .subquery()
    )
    query = (
        select(
            shadow.status,
            shadow.choice_category_id,
            shadow.confidence,
            shadow.cost,
            shadow.truncated,
            ranked.c.category_id.label("accepted_category"),
            proposal.semantic_provider,
            proposal.semantic_model,
            proposal.normalized_candidate,
        )
        .join(
            proposal,
            (proposal.id == shadow.proposal_id) & (proposal.ledger_id == ledger_id),
        )
        .outerjoin(
            transaction,
            (transaction.created_from_proposal_id == proposal.id)
            & (transaction.ledger_id == ledger_id)
            & (transaction.status == TransactionStatus.CONFIRMED)
            & (proposal.status == "accepted"),
        )
        .outerjoin(
            ranked, (ranked.c.transaction_id == transaction.id) & (ranked.c.rank == 1)
        )
        .where(shadow.ledger_id == ledger_id)
        # Candidates are bounded at 4 MiB each; avoid retaining a large batch.
        .execution_options(yield_per=10)
    )
    report = ShadowReport()
    with engine.connect() as connection:
        unclassified = connection.scalar(
            select(Category.id).where(
                Category.ledger_id == ledger_id,
                Category.is_system,
                Category.name == SYSTEM_FALLBACK[0],
            )
        )
        for row in connection.execute(query):
            report.statuses[row.status] += 1
            report.truncated += int(row.truncated)
            if row.cost is not None:
                with localcontext() as context:
                    context.prec = 50
                    report.cost += row.cost
            elif row.status != "skipped":
                report.unknown_cost += 1
            if row.status != "ok":
                continue
            if row.accepted_category is None:
                report.unlabeled += 1
                continue
            bucket = sum(
                row.confidence >= boundary
                for boundary in (Decimal(".5"), Decimal(".8"), Decimal(".95"))
            )
            matches = row.choice_category_id == row.accepted_category
            report.buckets[bucket].add(matches)
            if row.semantic_provider != "gemini" or not (
                row.semantic_model or ""
            ).startswith("gemini-4-argon"):
                report.excluded_baseline += 1
                continue
            try:
                original = SemanticProposal.model_validate_json(
                    json.dumps(row.normalized_candidate)
                )
                largest = min(
                    original.allocations,
                    key=lambda a: (-a.amount, str(a.category_id or unclassified)),
                )
                baseline = largest.category_id or unclassified
            except (ValueError, TypeError):
                report.excluded_baseline += 1
                continue
            if baseline is None:
                report.excluded_baseline += 1
                continue
            report.argon.add(baseline == row.accepted_category)
            report.paired_decision.add(matches)
            report.agreement.add(baseline == row.choice_category_id)
    return report
