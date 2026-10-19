import importlib
import importlib.util
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import ValidationError


@pytest.fixture
def contracts() -> ModuleType:
    assert importlib.util.find_spec("app.categories.contracts") is not None, (
        "Category contracts must exist"
    )
    return importlib.import_module("app.categories.contracts")


@pytest.mark.parametrize("name", ["  Food  ", "é", "e\u0301", "A  B", "a" * 100])
def test_name_trim_without_normalization(contracts: ModuleType, name: str) -> None:
    data = contracts.CategoryCreate(name=name, direction_scope="both")
    assert data.name == name.strip()
    assert data.sort_order == 0


@pytest.mark.parametrize(
    "name", ["", " \t\n ", "a" * 101, "a\x00b", "a\nb", "a\x7fb", "\ud800", 5, None]
)
def test_invalid_names(contracts: ModuleType, name: object) -> None:
    with pytest.raises(ValidationError):
        contracts.CategoryCreate(name=name, direction_scope="outflow")


@pytest.mark.parametrize("sort", [-2147483648, 2147483647])
def test_int32_boundaries(contracts: ModuleType, sort: int) -> None:
    assert (
        contracts.CategoryCreate(
            name="Food", direction_scope="inflow", sort_order=sort
        ).sort_order
        == sort
    )


@pytest.mark.parametrize("sort", [True, False, "1", 1.0, -2147483649, 2147483648, None])
def test_sort_is_strict_int32(contracts: ModuleType, sort: object) -> None:
    with pytest.raises(ValidationError):
        contracts.CategoryCreate(name="Food", direction_scope="both", sort_order=sort)


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"name": None},
        {"sort_order": None},
        {"is_active": None},
        {"is_active": 1},
        {"is_active": "false"},
        {"direction_scope": "both"},
        {"id": "x"},
        {"ledger_id": "x"},
        {"user_id": "x"},
        {"is_system": False},
        {"created_at": "x"},
        {"updated_at": "x"},
    ],
)
def test_patch_rejects_empty_null_and_immutable(
    contracts: ModuleType, data: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        contracts.CategoryPatch.model_validate(data)


def test_patch_tracks_only_supplied_fields_and_schema(contracts: ModuleType) -> None:
    patch = contracts.CategoryPatch(is_active=False, sort_order=0)
    assert patch.model_fields_set == {"is_active", "sort_order"}
    assert patch.is_active is False and patch.sort_order == 0
    schema = contracts.CategoryPatch.model_json_schema()
    assert schema["additionalProperties"] is False
    assert "required" not in schema
    for field in schema["properties"].values():
        assert "anyOf" not in field and field["type"] != "null"
        assert "default" not in field


@pytest.mark.parametrize("scope", [None, "OUTFLOW", "invalid", 1, True])
def test_scope_allowlist(contracts: ModuleType, scope: object) -> None:
    with pytest.raises(ValidationError):
        contracts.CategoryCreate(name="Food", direction_scope=scope)


@pytest.mark.parametrize(
    "state,index,expected",
    [
        ("23505", "ux_categories_ledger_lower_name", True),
        ("23505", "users_auth_subject_key", False),
        ("23503", "ux_categories_ledger_lower_name", False),
        (None, "ux_categories_ledger_lower_name", False),
    ],
)
def test_only_exact_database_name_conflicts(
    state: str | None, index: str, expected: bool
) -> None:
    from sqlalchemy.exc import DBAPIError

    from app.categories.service import _name_conflict

    original = Exception("synthetic-private-sentinel")
    original.sqlstate = state  # type: ignore[attr-defined]
    original.diag = SimpleNamespace(constraint_name=index)  # type: ignore[attr-defined]
    assert _name_conflict(DBAPIError(None, None, original)) is expected
