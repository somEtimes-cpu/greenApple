from decimal import Decimal, localcontext
from importlib import import_module
from uuid import uuid4

import pytest
from pydantic import ValidationError
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support"]


def input_values() -> dict[str, object]:
    contracts = import_module("app.transactions.allocations_contracts")
    return dict(
        category_id=uuid4(),
        amount=Decimal("682.1723"),
        source=contracts.AllocationSource.USER,
        confidence=None,
        user_confirmed=False,
    )


@private_transaction_failures
def test_strict_allocation_input() -> None:
    contracts = import_module("app.transactions.allocations_contracts")
    values = input_values()
    accepted = contracts.AllocationInput(**values)
    ensure(accepted.confidence is None and not accepted.user_confirmed)
    ensure(str(values["category_id"]) not in repr(accepted))
    ensure(str(values["amount"]) not in str(accepted))
    for name in values:
        data = dict(values)
        del data[name]
        with pytest.raises(ValidationError):
            contracts.AllocationInput(**data)
    for name, invalid in (
        ("category_id", str(uuid4())),
        ("source", "user"),
        ("user_confirmed", 1),
        ("user_confirmed", "false"),
        ("ledger_id", uuid4()),
        ("amount", 1),
        ("amount", "1"),
        ("amount", True),
        ("amount", 1.2),
        ("amount", Decimal("0")),
        ("amount", Decimal("1.00001")),
        ("amount", Decimal("NaN")),
        ("amount", Decimal("Infinity")),
        ("amount", Decimal("1e30")),
    ):
        with pytest.raises(ValidationError):
            contracts.AllocationInput(**{**values, name: invalid})
    with pytest.raises(ValidationError):
        accepted.amount = Decimal("1")
    with pytest.raises(ValidationError):
        contracts.AllocationInput.model_validate(
            contracts.AllocationInput.model_construct(**{**values, "amount": 1.5})
        )


@pytest.mark.parametrize(
    "case",
    [
        "none",
        "zero",
        "one",
        "trailing",
        "scale",
        "float",
        "string",
        "bool",
        "int",
        "nan",
        "infinity",
        "negative",
        "over",
    ],
)
@private_transaction_failures
def test_confidence_exactness(case: str) -> None:
    contracts = import_module("app.transactions.allocations_contracts")
    values = input_values()
    cases = {
        "none": None,
        "zero": Decimal("0"),
        "one": Decimal("1"),
        "trailing": Decimal("0.7312000"),
        "scale": Decimal("0.73121"),
        "float": 0.7,
        "string": "0.7",
        "bool": True,
        "int": 1,
        "nan": Decimal("NaN"),
        "infinity": Decimal("Infinity"),
        "negative": Decimal("-0.0001"),
        "over": Decimal("1.0001"),
    }
    with localcontext() as context:
        context.prec = 2
        if case in {"none", "zero", "one", "trailing"}:
            record = contracts.AllocationInput(**{**values, "confidence": cases[case]})
            ensure(record.confidence == cases[case])
        else:
            with pytest.raises(ValidationError):
                contracts.AllocationInput(**{**values, "confidence": cases[case]})
