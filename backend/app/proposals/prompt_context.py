"""Per-request opaque option labels; database identifiers never cross transport."""

import json
from typing import Any
from uuid import UUID, uuid4

from app.proposals.semantic_contracts import (
    MAX_PERSONAL_CONTEXT_CHARS,
    InterpretationContext,
)


def prompt_context(
    context: InterpretationContext,
) -> tuple[dict[str, Any], dict[UUID, UUID], dict[UUID, UUID]]:
    categories = {category.id: uuid4() for category in context.categories}
    methods = {method.id: uuid4() for method in context.payment_methods}
    payload = context.model_dump(mode="json")
    for row in payload["categories"]:
        row["id"] = str(categories[UUID(row["id"])])
    for row in payload["payment_methods"]:
        row["id"] = str(methods[UUID(row["id"])])
    for row in payload["merchant_history"]:
        method = (
            methods.get(UUID(row["payment_method_id"]))
            if row["payment_method_id"]
            else None
        )
        row["payment_method_id"] = str(method) if method else None
        row["allocation_category_ids"] = [
            str(categories[UUID(key)]) if key and UUID(key) in categories else None
            for key in row["allocation_category_ids"]
        ]
    personal = payload["personalization"]
    for rows in personal.values():
        rows[:] = [row for row in rows if UUID(row["category_id"]) in categories]
        for row in rows:
            row["category_id"] = str(categories[UUID(row["category_id"])])
    # Bound the actual escaped JSON representation, not just Unicode input lengths.
    for key in ("merchant_profile", "item_mappings", "preferences"):
        while (
            personal[key]
            and len(json.dumps(personal, ensure_ascii=True))
            > MAX_PERSONAL_CONTEXT_CHARS
        ):
            personal[key].pop()
    return (
        payload,
        {label: key for key, label in categories.items()},
        {label: key for key, label in methods.items()},
    )
