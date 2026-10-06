import importlib
import importlib.util
from decimal import (
    ROUND_DOWN,
    ROUND_UP,
    Decimal,
    Inexact,
    Rounded,
    getcontext,
    localcontext,
)

import pytest
import transaction_support as support
from sqlalchemy.dialects.postgresql import dialect as postgres_dialect
from sqlalchemy.engine import Dialect

from app.db.transaction_amount import TransactionAmount

pytest_plugins = ["transaction_support"]


def dialect() -> Dialect:
    # SQLAlchemy's bundled dialect constructor lacks its return annotation.
    return postgres_dialect()  # type: ignore[no-untyped-call]


def implementation() -> type[TransactionAmount]:
    assert importlib.util.find_spec("app.db.transaction_amount") is not None, (
        "Transaction amount binding must exist"
    )
    return TransactionAmount


@pytest.mark.parametrize("case", ["valid", "invalid", "null", "sql_type"])
@support.private_transaction_failures
def test_binding_cases(case: str) -> None:
    module = implementation()

    def work() -> None:
        binding = module()
        if case == "valid":
            for raw, expected in (
                ("0", "0.0000"),
                ("-0", "0.0000"),
                ("0.0001", "0.0001"),
                ("682.1723", "682.1723"),
                ("999999999999999.9999", "999999999999999.9999"),
                ("682.1723000", "682.1723"),
                ("0E+999999999", "0.0000"),
            ):
                result = binding.process_bind_param(Decimal(raw), dialect())
                support.ensure(result == Decimal(expected))
                support.ensure(str(result) == expected)
        elif case == "invalid":
            values = [
                Decimal(raw)
                for raw in (
                    "-0.0001",
                    "1000000000000000",
                    "1.00001",
                    "NaN",
                    "sNaN",
                    "Infinity",
                    "-Infinity",
                    "1E+999999999",
                    "1E-999999999",
                    "-1E-999999999",
                )
            ] + [1.2, 1, True, "682.1723"]
            for value in values:
                with pytest.raises(ValueError) as error:
                    binding.process_bind_param(value, dialect())
                support.ensure(str(error.value) == "Invalid transaction amount")
        elif case == "null":
            support.ensure(binding.process_bind_param(None, dialect()) is None)
        else:
            support.ensure(str(binding.compile(dialect=dialect())) == "NUMERIC(19, 4)")
            support.ensure(binding.cache_ok is True)

    work()


@pytest.mark.parametrize("rounding", [ROUND_DOWN, ROUND_UP])
@support.private_transaction_failures
def test_binding_ignores_ambient_context(rounding: str) -> None:
    module = implementation()

    def work() -> None:
        with localcontext() as ambient:
            ambient.prec = 2
            ambient.rounding = rounding
            ambient.traps[Inexact] = True
            ambient.traps[Rounded] = True
            before = ambient.copy()
            result = module().process_bind_param(
                Decimal("999999999999999.999900"), dialect()
            )
            support.ensure(str(result) == "999999999999999.9999")
            with pytest.raises(ValueError):
                module().process_bind_param(Decimal("1.00001"), dialect())
            current = getcontext()
            support.ensure(current.prec == before.prec)
            support.ensure(current.rounding == before.rounding)
            support.ensure(
                current.flags == before.flags and current.traps == before.traps
            )

    work()
