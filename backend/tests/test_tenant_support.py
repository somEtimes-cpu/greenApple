from dataclasses import FrozenInstanceError, fields
from uuid import uuid4

import pytest
from tenant_support import Tenant, TenantPair


def test_tenant_records_are_immutable_and_not_permissions() -> None:
    tenant = Tenant("private-subject", uuid4(), uuid4())
    pair = TenantPair(tenant, tenant, None)
    assert {field.name for field in fields(tenant)} == {
        "subject",
        "user_id",
        "ledger_id",
    }
    assert {field.name for field in fields(pair)} == {"a", "b", "shared_ledger_id"}
    with pytest.raises(FrozenInstanceError):
        tenant.subject = "changed"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        pair.shared_ledger_id = uuid4()  # type: ignore[misc]
    for value in (tenant.subject, str(tenant.user_id), str(tenant.ledger_id)):
        assert value not in repr(tenant) + repr(pair)
