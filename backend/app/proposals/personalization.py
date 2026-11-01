"""Bounded ledger memory for prompts; deterministic policy lives in preferences."""

from collections.abc import Sequence
from datetime import date
from itertools import islice

from sqlalchemy import Connection, select

from app.auth.ledger import LedgerAccess
from app.category_preferences.contracts import normalize_concept
from app.merchants.items import exact_item_mappings
from app.merchants.service import normalize_merchant_name
from app.merchants.stats import merchant_category_profile
from app.models import Merchant
from app.models import UserCategoryPreference as Preference
from app.proposals.semantic_contracts import (
    MAX_CONTEXT_MAPPINGS,
    MAX_CONTEXT_PREFERENCES,
    MAX_CONTEXT_PROFILE,
    ContextCategory,
    ContextItemMapping,
    ContextMerchantCategory,
    ContextPreference,
    PersonalizationContext,
)

MAX_CANDIDATE_CONCEPTS = 500


def candidate_concepts(descriptions: Sequence[str]) -> set[str]:
    """Lexical candidates only; unknown semantic concepts wait for model output."""
    concepts: set[str] = set()
    examined = 0
    seen: set[str] = set()
    for description in islice(descriptions, 500):
        normalized = normalize_merchant_name(description)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        words = normalized.split()
        for start in range(len(words)):
            phrase = ""
            for end in range(start, len(words)):
                phrase = f"{phrase} {words[end]}".strip()
                if len(phrase) > 64:
                    break
                examined += 1
                try:
                    concepts.add(normalize_concept(phrase))
                except ValueError:
                    pass
                if examined >= MAX_CANDIDATE_CONCEPTS:
                    return concepts
    return concepts


def personal_context(
    *,
    connection: Connection,
    access: LedgerAccess,
    today: date,
    merchant_hint: str | None,
    descriptions: Sequence[str],
    concepts: set[str],
    categories: list[ContextCategory],
) -> PersonalizationContext:
    available = {category.id: category for category in categories}
    mappings = [
        ContextItemMapping(
            descriptor=row.descriptor,
            category_id=row.category_id,
            observation_count=row.observation_count,
            confidence=row.confidence,
        )
        for row in exact_item_mappings(
            connection=connection,
            access=access,
            merchant_name=merchant_hint,
            descriptions=descriptions,
        )
        if row.category_id in available and len(row.descriptor) <= 256
    ][:MAX_CONTEXT_MAPPINGS]
    merchant_key = normalize_merchant_name(merchant_hint)
    merchant_id = (
        connection.scalar(
            select(Merchant.id).where(
                Merchant.ledger_id == access.ledger_id,
                Merchant.normalized_name == merchant_key,
            )
        )
        if merchant_key
        else None
    )
    profile = (
        [
            ContextMerchantCategory(
                category_id=row.category_id,
                category_name=available[row.category_id].name,
                share=row.share,
            )
            for row in merchant_category_profile(
                access,
                merchant_id,
                today,
                connection=connection,
                limit=MAX_CONTEXT_PROFILE,
            )
            if row.category_id in available
        ]
        if merchant_id
        else []
    )
    preferences = (
        [
            ContextPreference(
                concept_key=row.concept_key,
                category_id=row.preferred_category_id,
                source=row.source,
            )
            for row in connection.execute(
                select(
                    Preference.concept_key,
                    Preference.preferred_category_id,
                    Preference.source,
                )
                .where(
                    Preference.ledger_id == access.ledger_id,
                    Preference.concept_key.in_(concepts),
                    Preference.preferred_category_id.in_(available),
                )
                .order_by(
                    (Preference.source == "user").desc(),
                    Preference.confidence.desc(),
                    Preference.concept_key,
                )
                .limit(MAX_CONTEXT_PREFERENCES)
            )
        ]
        if concepts and available
        else []
    )
    return PersonalizationContext(
        item_mappings=mappings, merchant_profile=profile, preferences=preferences
    )
