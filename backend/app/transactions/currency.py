"""Pinned code-only ISO 4217 membership, without runtime network access."""

import hashlib
import json
import re
from functools import lru_cache
from importlib.resources import files

_CATALOG_SHA256 = "819793910b2c8dc345402c0f10e10441195c56c36d2496538e701339e2dc14d2"


class CurrencyCatalogUnavailable(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Currency catalog unavailable")


@lru_cache(maxsize=1)
def _load_catalog() -> frozenset[str]:
    result = None
    try:
        raw = files("app").joinpath("data/iso4217_codes.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != _CATALOG_SHA256:
            raise ValueError("Invalid pinned currency catalog")
        data = json.loads(raw.decode("utf-8"))
        codes = data["codes"]
        if (
            type(data["version"]) is int
            and data["version"] == 1
            and isinstance(codes, list)
            and codes
            and all(
                isinstance(code, str) and re.fullmatch(r"[A-Z]{3}", code)
                for code in codes
            )
            and codes == sorted(set(codes))
            and not {"XTS", "XXX"}.intersection(codes)
        ):
            result = frozenset(codes)
    except (OSError, ValueError, TypeError, KeyError):
        pass
    if result is None:
        raise CurrencyCatalogUnavailable from None
    return result


def validate_currency(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[A-Z]{3}", value) is None:
        raise ValueError("Invalid transaction currency")
    if value not in _load_catalog():
        raise ValueError("Invalid transaction currency")
    return value
