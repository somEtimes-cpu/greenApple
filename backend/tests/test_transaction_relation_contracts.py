from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.transactions.relation_contracts import RelationCreate


@pytest.mark.parametrize("amount", ["0", "-1", "0.00001", "NaN", 1, 0.1, True])
def test_relation_money_is_positive_exact_string(amount: object) -> None:
    with pytest.raises(ValidationError):
        RelationCreate.model_validate(
            dict(
                to_transaction_id=str(uuid4()), relation_type="refund_of", amount=amount
            )
        )


def test_relation_wire_is_small_and_cannot_set_authority() -> None:
    data = dict(
        to_transaction_id=str(uuid4()), relation_type="refund_of", amount="0.0001"
    )
    assert RelationCreate.model_validate(data).amount == "0.0001"
    for name in ("ledger_id", "created_by_user_id", "user_confirmed", "confidence"):
        with pytest.raises(ValidationError):
            RelationCreate.model_validate(data | {name: "forbidden"})
