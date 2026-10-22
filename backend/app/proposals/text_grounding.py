"""Deterministic text facts; the model selects facts, never supplies money."""

import re
import unicodedata
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import Field

from app.extraction.contracts import Confidence, _ExtractionModel
from app.proposals.date_grounding import _grounded_date
from app.proposals.semantic_contracts import (
    AllocationCandidate,
    InterpretationContext,
    Label,
    ReviewReason,
    SemanticProposal,
    TransactionCandidate,
)
from app.transactions.contracts import Direction, Kind
from app.transactions.currency import validate_currency

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE = re.compile(
    rf"(?<!\w)(?:[0-9]{{4}}[-/.][0-9]{{1,2}}[-/.][0-9]{{1,2}}|"
    rf"[0-9]{{1,2}}[-/.][0-9]{{1,2}}[-/.][0-9]{{2,4}}|"
    rf"{_MONTH}\.?\s+[0-9]{{1,2}}(?:st|nd|rd|th)?[,]?\s+[0-9]{{4}}|"
    rf"[0-9]{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?[,]?\s+[0-9]{{4}})(?!\w)",
    re.IGNORECASE,
)
_NON_MONEY = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"(?<!\w){_MONTH}\.?\s+[0-9]{{1,2}}(?:st|nd|rd|th)?(?!\w)",
        rf"(?<!\w)[0-9]{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\.?(?!\w)",
        r"(?<!\w)[0-9]{1,2}(?::[0-9]{2})?\s*(?:a\.?m\.?|p\.?m\.?)(?!\w)",
    )
)
_NUMBER = re.compile(
    r"(?<![\w.,:+/−–-])(?P<prefix>[A-Za-z]{3})?"
    r"(?P<amount>[0-9]+(?:\.[0-9]{1,4})?)(?P<suffix>[A-Za-z]{3})?"
    r"(?!\w|[.,:/−–-][0-9])"
)
_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "₩": "KRW",
    "₽": "RUB",
    "₺": "TRY",
    "₪": "ILS",
    "₫": "VND",
    "฿": "THB",
    "₱": "PHP",
}
_WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()


class TextChoices(_ExtractionModel):
    direction: Direction | None
    transaction_kind: Kind | None
    occurred_on: date | None
    category_id: UUID | None
    overall_confidence: Confidence | None
    review_reasons: list[ReviewReason] = Field(max_length=20)
    amount_candidate_index: int | None
    payment_method_id: UUID | None
    payment_method_hint: Label | None
    merchant_display_name: Label | None
    source_name: Label | None


def extract_amount_candidates(text: str) -> list[str]:
    """Keep exact strings; never accept a fragment of an unsupported number."""
    dates: list[tuple[int, int]] = []
    for pattern in (_DATE, *_NON_MONEY):
        for match in pattern.finditer(text):
            if not any(
                start < match.end() and match.start() < end for start, end in dates
            ):
                dates.append(match.span())
    candidates = []
    for match in _NUMBER.finditer(text):
        if any(start < match.end() and match.start() < end for start, end in dates):
            continue
        if re.search(r"[+−–-]\s*(?:[^\w\s]|[A-Za-z]{3})?\s*$", text[: match.start()]):
            continue
        try:
            for code in (match.group("prefix"), match.group("suffix")):
                if code:
                    validate_currency(code.upper())
        except ValueError:
            continue
        value = match.group("amount")
        if Decimal(value) < Decimal("1000000000000000"):
            candidates.append(value)
    return candidates


def text_currency(text: str, default: str) -> tuple[str, bool]:
    codes: list[str] = []
    uncertain_code = False
    for match in re.finditer(r"(?<![A-Za-z])[A-Za-z]{3}(?![A-Za-z])", text):
        token = match.group()
        adjacent = re.search(r"[0-9]\s*$", text[: match.start()]) or re.match(
            r"\s*[0-9]", text[match.end() :]
        )
        explicit = adjacent or re.search(
            r"\b(?:in|currency)\s+$", text[: match.start()], re.IGNORECASE
        )
        try:
            code = validate_currency(token.upper())
            if explicit and code not in codes:
                codes.append(code)
            elif not explicit and token.isupper():
                uncertain_code = True
        except ValueError:
            pass
    symbols = list(
        dict.fromkeys(char for char in text if unicodedata.category(char) == "Sc")
    )
    if len(codes) == 1:
        code = codes[0]
        compatible = {
            "$": {"USD", "CAD", "AUD", "NZD", "SGD", "HKD"},
            "¥": {"JPY", "CNY"},
            "€": {"EUR"},
            "£": {"GBP"},
        }
        return code, uncertain_code or any(
            code not in compatible.get(symbol, {_SYMBOLS.get(symbol)})
            for symbol in symbols
        )
    if codes:
        # Conflicting explicit currencies cannot justify choosing one silently.
        return codes[0], True
    if len(symbols) == 1:
        symbol = next(iter(symbols))
        return _SYMBOLS.get(symbol, default), symbol in {
            "$",
            "¥",
        } or symbol not in _SYMBOLS
    if symbols:
        return _SYMBOLS.get(symbols[0], default), True
    ambiguous = bool(
        re.search(r"\b(?:dollars?|yen|yuan|pounds?|euros?)\b", text, re.IGNORECASE)
    )
    return default, uncertain_code or ambiguous


def grounded_text_date(text: str, suggested: date | None, today: date) -> date | None:
    words = set(re.findall(r"[a-z]+", text.lower()))
    relative = set()
    if "today" in words:
        relative.add(today)
    if "yesterday" in words:
        relative.add(today - timedelta(days=1))
    for index, day in enumerate(_WEEKDAYS):
        if day in words:
            relative.add(today - timedelta(days=(today.weekday() - index) % 7))
    spans = [match.group() for match in _DATE.finditer(text)]
    if relative and relative != {suggested}:
        return None
    # Only date spans may contribute components; money/counts cannot fill gaps.
    if spans and any(
        _grounded_date(span, suggested, today) != suggested for span in spans
    ):
        return None
    return suggested if suggested and (relative or spans) else None


def grounded_label(text: str, label: str | None) -> str | None:
    if label is None:
        return None
    match = re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text, re.IGNORECASE)
    return match.group() if match else None


def text_proposal(
    choices: TextChoices, text: str, context: InterpretationContext
) -> SemanticProposal:
    candidates = extract_amount_candidates(text)
    index = choices.amount_candidate_index
    amount = (
        Decimal(candidates[index])
        if index is not None and 0 <= index < len(candidates)
        else None
    )
    currency, ambiguous_currency = text_currency(text, context.ledger_default_currency)
    occurred_on = grounded_text_date(text, choices.occurred_on, context.today)
    category = next(
        (c for c in context.categories if c.id == choices.category_id), None
    )
    method = next(
        (m for m in context.payment_methods if m.id == choices.payment_method_id), None
    )
    hint = grounded_label(text, choices.payment_method_hint)
    reasons = list(choices.review_reasons)
    if len(candidates) > 1:
        reasons.append("ambiguous_amount")
    if ambiguous_currency:
        reasons.append("ambiguous_currency")
    if choices.category_id is not None and category is None:
        reasons.append("unknown_category")
    if method is None and (choices.payment_method_id is not None or hint is not None):
        reasons.append("unknown_payment_method")
    missing: tuple[tuple[object, ReviewReason], ...] = (
        (amount, "missing_total"),
        (occurred_on, "missing_date"),
        (choices.direction, "missing_direction"),
        (choices.transaction_kind, "missing_transaction_kind"),
        (category, "unclassified"),
    )
    reasons.extend(reason for value, reason in missing if value is None)
    return SemanticProposal(
        transaction=TransactionCandidate(
            direction=choices.direction,
            transaction_kind=choices.transaction_kind,
            amount=amount,
            currency=currency,
            occurred_on=occurred_on,
            merchant_display_name=grounded_label(text, choices.merchant_display_name),
            source_name=grounded_label(text, choices.source_name),
            payment_method_id=method.id if method else None,
            payment_method_hint=hint,
        ),
        allocations=[
            AllocationCandidate(
                category_id=category.id if category else None,
                category_name=category.name if category else "Unclassified",
                amount=amount,
                confidence=choices.overall_confidence or Decimal(0),
                rationale_code=None if category else "unclassified",
            )
        ]
        if amount is not None and amount != 0
        else [],
        overall_confidence=choices.overall_confidence,
        needs_review=True,
        review_reasons=list(dict.fromkeys(reasons)),
    )
