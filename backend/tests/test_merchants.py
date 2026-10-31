import pytest

from app.merchants.service import normalize_merchant_name


@pytest.mark.parametrize(
    "value, expected",
    [
        (None, None),
        ("", None),
        (" \t\n　", None),
        (" Costco ", "costco"),
        ("COSTCO", "costco"),
        ("Ｃｏｓｔｃｏ", "costco"),
        ("Straße", "strasse"),
        ("  Two\t \nNames  ", "two names"),
        ("Coffee ☕🧑‍🍳", "coffee ☕🧑‍🍳"),
        ("A-B & C!", "a-b & c!"),
        ("Café", "café"),
        ("Cafe\u0301", "café"),
        ("ß" * 255, "ss" * 255),
    ],
)
def test_normalization(value: str | None, expected: str | None) -> None:
    assert normalize_merchant_name(value) == expected
