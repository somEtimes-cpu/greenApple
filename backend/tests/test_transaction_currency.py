import json
import subprocess
import sys
from importlib import import_module, util
from pathlib import Path
from zipfile import ZipFile

import pytest
from transaction_support import ensure, private_transaction_failures

pytest_plugins = ["transaction_support"]


@private_transaction_failures
def test_currency_catalog_and_packaging(tmp_path: Path) -> None:
    ensure(util.find_spec("app.transactions.currency") is not None)
    module = import_module("app.transactions.currency")
    for code in ("USD", "EUR", "JPY", "BGN", "DEM", "AFA", "XAU", "XDR"):
        ensure(module.validate_currency(code) == code)
    for code in ("XXX", "XTS", "ZZZ", "usd", " USD", "USD ", "US", "USDX", "ＵＳＤ"):
        with pytest.raises(ValueError):
            module.validate_currency(code)
    build = subprocess.run(
        [
            "uv",
            "build",
            "--offline",
            "--package",
            "personal-expense-intelligence-backend",
            "--wheel",
            "--out-dir",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    ensure(build.returncode == 0)
    wheels = list(tmp_path.glob("*.whl"))
    ensure(len(wheels) == 1)
    with ZipFile(wheels[0]) as archive:
        catalog = json.loads(archive.read("app/data/iso4217_codes.json"))
    ensure(
        catalog["codes"] == sorted(set(catalog["codes"]))
        and len(catalog["codes"]) == 305
    )
    ensure(len(catalog["sources"]) == 2)
    for source in catalog["sources"]:
        ensure(
            source["url"].startswith("https://www.six-group.com/")
            and len(source["sha256"]) == 64
            and bool(source["published"])
        )
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "from app.transactions.currency import validate_currency; "
            "assert validate_currency('DEM') == 'DEM'; print('offline-catalog-ok')",
            str(wheels[0]),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    ensure(result.returncode == 0 and result.stdout.strip() == "offline-catalog-ok")


@private_transaction_failures
def test_currency_missing_or_corrupt_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ensure(util.find_spec("app.transactions.currency") is not None)
    module = import_module("app.transactions.currency")
    module._load_catalog.cache_clear()
    monkeypatch.setattr(module, "files", lambda _: tmp_path)
    try:
        with pytest.raises(
            module.CurrencyCatalogUnavailable, match="Currency catalog unavailable"
        ):
            module.validate_currency("USD")
    finally:
        module._load_catalog.cache_clear()


@private_transaction_failures
def test_currency_valid_json_corruption_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = import_module("app.transactions.currency")
    original = json.loads(
        (Path(__file__).parents[1] / "app/data/iso4217_codes.json").read_text()
    )
    original["codes"].remove("USD")
    target = tmp_path / "data"
    target.mkdir()
    (target / "iso4217_codes.json").write_text(json.dumps(original))
    module._load_catalog.cache_clear()
    monkeypatch.setattr(module, "files", lambda _: tmp_path)
    try:
        with pytest.raises(module.CurrencyCatalogUnavailable):
            module.validate_currency("EUR")
    finally:
        module._load_catalog.cache_clear()
