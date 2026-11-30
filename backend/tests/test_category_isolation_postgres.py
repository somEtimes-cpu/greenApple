import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4
from xml.etree import ElementTree

import httpx
import psycopg
import pytest
from psycopg import sql
from sqlalchemy import Engine, delete, select
from tenant_support import (
    TenantScenario,
    assert_insufficient_role,
    assert_no_foreign_ids,
    assert_private_not_found,
    assert_same_private_not_found,
    assert_valid_access,
)
from test_category_http import (
    HTTPSetup,
    assert_ordered_category_ids,
    headers,
    path,
    reserved_post,
)
from test_category_http import category_http_setup as _setup

from app.models import Category, Ledger, LedgerMembership, User

category_http_setup = _setup

_STATE_FAILURE = "Denied request changed independently observed private state"


class _StateChanged(AssertionError):
    pass


def private_state_failures[**P](test: Callable[P, None]) -> Callable[P, None]:
    @wraps(test)
    def checked(*args: P.args, **kwargs: P.kwargs) -> None:
        changed = False
        try:
            test(*args, **kwargs)
        except _StateChanged:
            changed = True
        # Raise after the work and exception-handler frames have finished, so
        # neither raw caller locals nor the original traceback reach pytest.
        if changed:
            raise AssertionError(_STATE_FAILURE) from None

    return checked


@dataclass(frozen=True, slots=True, repr=False)
class PrivateSnapshot:
    # Keep every original row/column and dataclass's exact list equality, but
    # never let pytest/repr render the rows held by a caller's snapshot local.
    _rows: list[Any]

    def __repr__(self) -> str:
        return "<private database snapshot>"


def snapshot(scenario: TenantScenario) -> PrivateSnapshot:
    with scenario.engine.connect() as observer:
        return PrivateSnapshot(
            [
                list(observer.execute(select(model)).all())
                for model in (User, Ledger, LedgerMembership, Category)
            ]
        )


def unchanged(scenario: TenantScenario, before: PrivateSnapshot) -> None:
    __tracebackhide__ = True
    if snapshot(scenario) != before:
        raise _StateChanged(_STATE_FAILURE) from None


def state_report_failure(
    postgres_engine: Engine,
    tmp_path: Path,
    full_trace: bool,
    http_case: tuple[str, str] | None = None,
) -> str | None:
    # Return only fixed diagnostics. The payload-bearing capture/scan frame
    # must finish before the parent asserts, even if --full-trace ignores hiding.
    __tracebackhide__ = True
    source = tmp_path / "test_state_control.py"
    source.write_text(
        "import json\n"
        "import os\n"
        "from pathlib import Path\n"
        "from sqlalchemy import update\n"
        "from app.models import Category\n"
        "from test_category_isolation_postgres import "
        "category_http_setup, snapshot, unchanged\n"
        "def prepare(setup):\n"
        "    scenario, pair, _, _ = setup\n"
        "    with scenario.engine.begin() as connection:\n"
        "        for actor in (pair.a, pair.b):\n"
        "            key = scenario.insert_category(connection,\n"
        "                ledger_id=actor.ledger_id, name='Private category',\n"
        "                direction_scope='both')\n"
        "        foreign = key\n"
        "    before = snapshot(scenario)\n"
        "    Path(os.environ['GREENAPPLE_STATE_IDS']).write_text(json.dumps([\n"
        "        str(pair.b.user_id), str(pair.b.ledger_id), str(foreign)]))\n"
        "    with scenario.engine.begin() as connection:\n"
        "        connection.execute(update(Category).where(Category.id == foreign)\n"
        "            .values(sort_order=7))\n"
        "    return scenario, before\n"
        "def test_actual_state_preservation(category_http_setup):\n"
        "    scenario, before = prepare(category_http_setup)\n"
        "    print('SNAPSHOT_REPR', repr(before))\n"
        "    unchanged(scenario, before)\n"
    )
    if http_case is not None:
        method, kind = http_case
        source.write_text(
            "import json\n"
            "import os\n"
            "from pathlib import Path\n"
            "from sqlalchemy import select, update\n"
            "from app.models import Category\n"
            "import test_category_isolation_postgres as isolation\n"
            "category_http_setup = isolation.category_http_setup\n"
            "def install_mismatch(setup, monkeypatch):\n"
            "    scenario, pair, _, _ = setup\n"
            "    original = isolation.unchanged\n"
            "    def mutate():\n"
            "        with scenario.engine.begin() as connection:\n"
            "            key = connection.scalar(select(Category.id).where(\n"
            "                Category.ledger_id == pair.b.ledger_id))\n"
            "            if key is None:\n"
            "                raise AssertionError('Control category missing')\n"
            "            Path(os.environ['GREENAPPLE_STATE_IDS'])"
            ".write_text(json.dumps([\n"
            "                str(pair.b.user_id), str(pair.b.ledger_id), str(key)]))\n"
            "            connection.execute(update(Category)\n"
            "                .where(Category.id == key)\n"
            "                .values(sort_order=Category.sort_order + 1))\n"
            "    def changed_then_check(scenario, before):\n"
            "        mutate()\n"
            "        original(scenario, before)\n"
            "    monkeypatch.setattr(isolation, 'unchanged', changed_then_check)\n"
            "def test_actual_state_preservation(category_http_setup, monkeypatch):\n"
            "    install_mismatch(category_http_setup, monkeypatch)\n"
            "    isolation.test_foreign_child_equals_missing_and_preserves_state(\n"
            f"        category_http_setup, method={method!r}, kind={kind!r})\n"
        )
    source.chmod(0o600)
    plugin = tmp_path / "state_report_plugin.py"
    plugin.write_text(
        "import os\n"
        "from pathlib import Path\n"
        "import pytest\n"
        "@pytest.hookimpl(hookwrapper=True)\n"
        "def pytest_runtest_makereport(item, call):\n"
        "    outcome = yield\n"
        "    report = outcome.get_result()\n"
        "    if report.when == 'call':\n"
        "        Path(os.environ['GREENAPPLE_STATE_TRACE'])"
        ".write_text(str(report.longrepr))\n"
    )
    plugin.chmod(0o600)
    receipt, trace, report = (
        tmp_path / "private-ids",
        tmp_path / "traceback.txt",
        tmp_path / "failure.xml",
    )
    artifacts = (receipt, trace, report)
    for artifact in artifacts:
        descriptor = os.open(artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
    database = "greenapple_020_state_control_" + uuid4().hex + "_test"
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(
            (str(tmp_path), str(Path(__file__).parent.resolve()))
        ),
        "GREENAPPLE_TEST_DATABASE_URL": postgres_engine.url.set(
            database=database
        ).render_as_string(hide_password=False),
        "GREENAPPLE_STATE_IDS": str(receipt),
        "GREENAPPLE_STATE_TRACE": str(trace),
    }
    created = False
    try:
        # The parent and child use the unchanged local-target/empty-schema guard.
        # Never drop an existing target or clean a schema to enable the control.
        with psycopg.connect(
            postgres_engine.url.set(drivername="postgresql").render_as_string(
                hide_password=False
            ),
            autocommit=True,
        ) as admin:
            try:
                admin.execute("SET statement_timeout = '5s'")
                admin.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
                )
                created = True
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        "-p",
                        "conftest",
                        "-p",
                        "state_report_plugin",
                        str(source),
                        "-q",
                        "--verbosity=3",
                        "--tb=long",
                        "--showlocals",
                        *(["--full-trace"] if full_trace else []),
                        "--junitxml=" + str(report),
                    ],
                    cwd=tmp_path,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                traceback_text, report_text = trace.read_text(), report.read_text()
                xml = ElementTree.fromstring(report_text)
                failures = xml.findall(".//testcase/failure")
                intended = (
                    result.returncode == 1
                    and len(failures) == 1
                    and not xml.findall(".//testcase/error")
                    and "Denied request changed independently observed private state"
                    in traceback_text
                    and "test_actual_state_preservation" in traceback_text
                    and (
                        http_case is None
                        or "test_foreign_child_equals_missing_and_preserves_state"
                        in traceback_text
                    )
                )
                if not intended:
                    return "State control failed unexpectedly"
                forbidden = [UUID(key) for key in json.loads(receipt.read_text())]
                if len(set(forbidden)) != 3:
                    return "State control sentinel setup failed"
                leaking_channels = []
                for text, channel in (
                    (traceback_text, "traceback"),
                    (report_text, "JUnit"),
                    (result.stdout, "stdout"),
                    (result.stderr, "stderr"),
                ):
                    leaked = any(
                        value in text.lower()
                        for key in forbidden
                        for value in (str(key), key.hex)
                    )
                    if leaked:
                        leaking_channels.append(channel)
                if leaking_channels:
                    return (
                        "State-preservation diagnostics retained a private ID: "
                        + ", ".join(leaking_channels)
                    )
                if http_case is None and (
                    re.search(
                        r"(?m)^\s*before\s+= <private database snapshot>\s*$",
                        traceback_text,
                    )
                    is None
                ):
                    return "Visible caller snapshot was not redacted"
                if http_case is not None and (
                    "assert_same_private_not_found(foreign, missing)" in traceback_text
                ):
                    return "HTTP state work frame remained in the report"
                if not full_trace:
                    if "if snapshot(scenario) != before:" in traceback_text:
                        return "State assertion frame was not hidden"
            finally:
                if created:
                    admin.execute(
                        sql.SQL("DROP DATABASE {}").format(sql.Identifier(database))
                    )
    finally:
        for artifact in artifacts:
            artifact.unlink(missing_ok=True)
    return None


@pytest.mark.parametrize("full_trace", [False, True])
def test_state_preservation_failure_reports_are_private(
    postgres_engine: Engine, tmp_path: Path, full_trace: bool
) -> None:
    failure = state_report_failure(postgres_engine, tmp_path, full_trace)
    if failure is not None:
        raise AssertionError(failure) from None


@pytest.mark.parametrize("full_trace", [False, True])
@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
@pytest.mark.parametrize("kind", ["ordinary", "inactive", "system"])
def test_http_state_preservation_failure_reports_are_private(
    postgres_engine: Engine,
    tmp_path: Path,
    full_trace: bool,
    method: str,
    kind: str,
) -> None:
    failure = state_report_failure(
        postgres_engine, tmp_path, full_trace, (method, kind)
    )
    if failure is not None:
        raise AssertionError(failure) from None


@private_state_failures
def test_exact_private_lists_and_wrong_ledger_matrix(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token = category_http_setup
    keys: dict[UUID, list[UUID]] = {}
    with scenario.engine.begin() as connection:
        for actor in (pair.a, pair.b):
            keys[actor.ledger_id] = [
                scenario.insert_category(
                    connection,
                    ledger_id=actor.ledger_id,
                    name=name,
                    direction_scope="both",
                    is_active=active,
                    is_system=system,
                    sort_order=order,
                )
                for name, active, system, order in [
                    ("Unclassified", True, True, 0),
                    ("Matching ordinary", True, False, -1),
                    ("Matching inactive", False, False, -2),
                ]
            ]
    for actor, other in ((pair.a, pair.b), (pair.b, pair.a)):
        auth = headers(token, actor.subject)
        for status, indexes in (
            ("active", (1, 0)),
            ("inactive", (2,)),
            ("all", (1, 0, 2)),
        ):
            response = client.get(
                path(actor.ledger_id) + "?status=" + status, headers=auth
            )
            assert_valid_access(response, expected_status=200)
            assert response.headers["cache-control"] == "no-store"
            rows = response.json()["categories"]
            expected = [keys[actor.ledger_id][i] for i in indexes]
            assert_ordered_category_ids((row["id"] for row in rows), expected=expected)
            assert_no_foreign_ids(
                response.json(),
                forbidden=[*keys[other.ledger_id], other.user_id, other.ledger_id],
            )
        for method in ("GET", "POST", "PATCH", "DELETE"):
            before = snapshot(scenario)
            target = (
                path(other.ledger_id, keys[other.ledger_id][1])
                if method in {"PATCH", "DELETE"}
                else path(other.ledger_id)
            )
            response = client.request(
                method,
                target,
                headers=auth,
                json={"name": "Denied", "direction_scope": "both"}
                if method == "POST"
                else {"name": "Denied"}
                if method == "PATCH"
                else None,
            )
            assert_private_not_found(response)
            unchanged(scenario, before)


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
@pytest.mark.parametrize("kind", ["ordinary", "inactive", "system"])
@private_state_failures
def test_foreign_child_equals_missing_and_preserves_state(
    category_http_setup: HTTPSetup, method: str, kind: str
) -> None:
    scenario, pair, client, token = category_http_setup
    with scenario.engine.begin() as connection:
        keys = {
            actor.ledger_id: scenario.insert_category(
                connection,
                ledger_id=actor.ledger_id,
                name="Unclassified" if kind == "system" else "Private ordinary",
                direction_scope="both",
                is_active=kind != "inactive",
                is_system=kind == "system",
            )
            for actor in (pair.a, pair.b)
        }
    for actor, other in ((pair.a, pair.b), (pair.b, pair.a)):
        auth = headers(token, actor.subject)
        before = snapshot(scenario)
        kwargs: dict[str, Any] = (
            {"json": {"name": "Changed", "is_active": False}}
            if method == "PATCH"
            else {}
        )
        foreign = client.request(
            method, path(actor.ledger_id, keys[other.ledger_id]), headers=auth, **kwargs
        )
        missing = client.request(
            method, path(actor.ledger_id, uuid4()), headers=auth, **kwargs
        )
        assert_same_private_not_found(foreign, missing)
        unchanged(scenario, before)


@private_state_failures
def test_shared_roles_are_literal_and_fresh(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token = category_http_setup
    shared = pair.shared_ledger_id
    assert shared is not None
    with scenario.engine.begin() as connection:
        ordinary = scenario.insert_category(
            connection, ledger_id=shared, name="Editable", direction_scope="both"
        )
        system = scenario.insert_category(
            connection,
            ledger_id=shared,
            name="Unclassified",
            direction_scope="both",
            is_system=True,
        )
    editor, viewer = headers(token, pair.a.subject), headers(token, pair.b.subject)
    assert_valid_access(client.get(path(shared), headers=viewer), expected_status=200)
    before = snapshot(scenario)
    for method in ("POST", "PATCH", "DELETE"):
        target = path(shared) if method == "POST" else path(shared, ordinary)
        assert_insufficient_role(
            client.request(
                method,
                target,
                headers=viewer,
                json={"name": "Denied", "direction_scope": "both"}
                if method == "POST"
                else {"is_active": False}
                if method == "PATCH"
                else None,
            )
        )
        unchanged(scenario, before)
    with reserved_post(scenario, client, shared, editor) as response:
        assert_valid_access(response, expected_status=201)
    for role in ("owner", "editor"):
        scenario.commit_role_change(user_id=pair.a.user_id, ledger_id=shared, role=role)
        for method in ("PATCH", "DELETE"):
            before = snapshot(scenario)
            response = client.request(
                method,
                path(shared, system),
                headers=editor,
                json={"sort_order": 0} if method == "PATCH" else None,
            )
            assert (
                response.status_code == 409
                and response.json()["error"]["code"] == "category_system_immutable"
            ), "System category guard must reject even valid no-op mutations"
            unchanged(scenario, before)
    scenario.commit_role_change(user_id=pair.a.user_id, ledger_id=shared, role="viewer")
    assert_insufficient_role(
        client.patch(path(shared, ordinary), headers=editor, json={"is_active": False})
    )
    scenario.commit_role_change(user_id=pair.a.user_id, ledger_id=shared, role="editor")
    assert_valid_access(
        client.delete(path(shared, ordinary), headers=editor), expected_status=204
    )
    assert_valid_access(
        client.patch(path(shared, ordinary), headers=editor, json={"is_active": True}),
        expected_status=200,
    )
    scenario.commit_membership_removal(user_id=pair.a.user_id, ledger_id=shared)
    assert_private_not_found(client.get(path(shared), headers=editor))
    assert_private_not_found(
        client.patch(path(shared, ordinary), headers=editor, json={"name": "Changed"})
    )
    # Ownership in A still grants no permission on B or on revoked S.
    assert_private_not_found(client.get(path(pair.b.ledger_id), headers=editor))


@private_state_failures
def test_unknown_subject_does_not_provision(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token = category_http_setup
    before = snapshot(scenario)
    response = client.get(
        path(pair.a.ledger_id) + "?status=invalid", headers=headers(token, str(uuid4()))
    )
    assert_private_not_found(response)
    unchanged(scenario, before)


@pytest.mark.parametrize("topology", ["private", "shared", "multiple"])
@private_state_failures
def test_real_customization_survives_me(
    category_http_setup: HTTPSetup, topology: str
) -> None:
    scenario, pair, client, token = category_http_setup
    actor = scenario.commit_personal_via_me(client, token_for=token)
    with scenario.engine.begin() as connection:
        if topology == "shared":
            scenario.insert_membership(
                connection,
                user_id=pair.b.user_id,
                ledger_id=actor.ledger_id,
                role="viewer",
            )
    if topology == "multiple":
        other = scenario.commit_personal_via_me(client, token_for=token)
        with scenario.engine.begin() as connection:
            scenario.insert_membership(
                connection,
                user_id=actor.user_id,
                ledger_id=other.ledger_id,
                role="owner",
            )
    auth = headers(token, actor.subject)
    listing = client.get(path(actor.ledger_id), headers=auth).json()["categories"]
    food = UUID(next(row["id"] for row in listing if row["name"] == "Food"))
    assert_valid_access(
        client.patch(
            path(actor.ledger_id, food),
            headers=auth,
            json={"name": "Customized", "sort_order": -5, "is_active": False},
        ),
        expected_status=200,
    )
    with reserved_post(
        scenario, client, actor.ledger_id, auth, name="Food", direction_scope="inflow"
    ) as created:
        assert_valid_access(created, expected_status=201)
        before = snapshot(scenario)
        assert_valid_access(client.get("/api/v1/me", headers=auth), expected_status=200)
        unchanged(scenario, before)


@pytest.mark.parametrize("failure", [False, True])
def test_post_cleanup_preserves_other_scenario(
    category_http_setup: HTTPSetup,
    tenant_scenario: Callable[[], AbstractContextManager[TenantScenario]],
    failure: bool,
) -> None:
    scenario, pair, client, token = category_http_setup
    with tenant_scenario() as other:
        pair_b = other.commit_pair()
        with other.engine.begin() as connection:
            survivor = other.insert_category(
                connection,
                ledger_id=pair_b.a.ledger_id,
                name="Other scenario",
                direction_scope="both",
            )
        try:
            with reserved_post(
                scenario, client, pair.a.ledger_id, headers(token, pair.a.subject)
            ) as created:
                assert_valid_access(created, expected_status=201)
                key = UUID(created.json()["id"])
                if failure:
                    raise RuntimeError("Synthetic test failure")
        except RuntimeError:
            assert failure
        with scenario.engine.connect() as observer:
            assert (
                observer.scalar(select(Category.id).where(Category.id == key)) is None
            )
            assert (
                observer.scalar(select(Category.id).where(Category.id == survivor))
                == survivor
            )


def test_lost_response_cleanup_only_reserved_creation(
    category_http_setup: HTTPSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario, pair, client, token = category_http_setup
    real_post = client.post
    name = str(uuid4())

    def lost(*args: Any, **kwargs: Any) -> Any:
        result = real_post(*args, **kwargs)
        assert result.status_code == 201
        raise RuntimeError("Synthetic response lost after completed request")

    with monkeypatch.context() as patch:
        patch.setattr(client, "post", lost)
        with (
            pytest.raises(RuntimeError),
            reserved_post(
                scenario,
                client,
                pair.a.ledger_id,
                headers(token, pair.a.subject),
                name=name,
            ),
        ):
            pytest.fail("Lost response cannot reach the caller")
    with scenario.engine.connect() as observer:
        assert (
            observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
            is None
        )


@pytest.mark.parametrize("lost_rejection", [False, True])
def test_post_rejection_preserves_intervening_creation(
    category_http_setup: HTTPSetup,
    monkeypatch: pytest.MonkeyPatch,
    lost_rejection: bool,
) -> None:
    scenario, pair, client, token = category_http_setup
    auth, name = headers(token, pair.a.subject), str(uuid4())
    real_post, winners = client.post, []

    def race(*args: Any, **kwargs: Any) -> httpx.Response:
        winner = real_post(
            path(pair.a.ledger_id),
            headers=auth,
            json={"name": name, "direction_scope": "both"},
        )
        assert_valid_access(winner, expected_status=201)
        winners.append(UUID(winner.json()["id"]))
        rejected: httpx.Response = real_post(*args, **kwargs)
        assert rejected.status_code == 409
        if lost_rejection:
            raise RuntimeError("Synthetic rejected response lost")
        return rejected

    try:
        with monkeypatch.context() as patch:
            patch.setattr(client, "post", race)
            try:
                with reserved_post(
                    scenario, client, pair.a.ledger_id, auth, name=name
                ) as rejected:
                    assert not lost_rejection and rejected.status_code == 409
            except RuntimeError:
                assert lost_rejection
        with scenario.engine.connect() as observer:
            intact = (
                observer.scalar(select(Category.id).where(Category.id == winners[0]))
                == winners[0]
            )
        assert intact, "Rejected POST cleanup deleted another operation's row"
    finally:
        with scenario.engine.begin() as observer:
            observer.execute(delete(Category).where(Category.id.in_(winners)))


@pytest.mark.parametrize("outcome", ["transport", "500", "503", "invalid_success"])
def test_uncertain_post_without_receipt_refuses_name_adoption(
    category_http_setup: HTTPSetup,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    scenario, pair, client, token = category_http_setup
    auth, name = headers(token, pair.a.subject), str(uuid4())
    real_post, winners = client.post, []

    def unknown(*args: Any, **kwargs: Any) -> httpx.Response:
        winner = real_post(
            path(pair.a.ledger_id),
            headers=auth,
            json={"name": name, "direction_scope": "both"},
        )
        assert_valid_access(winner, expected_status=201)
        winners.append(UUID(winner.json()["id"]))
        if outcome == "transport":
            raise RuntimeError("Synthetic request outcome unknown")
        return httpx.Response(
            201 if outcome == "invalid_success" else int(outcome), json={}
        )

    failure: Exception | None = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(client, "post", unknown)
            try:
                with reserved_post(scenario, client, pair.a.ledger_id, auth, name=name):
                    pass
            except Exception as caught:
                failure = caught
        with scenario.engine.connect() as observer:
            intact = (
                observer.scalar(select(Category.id).where(Category.id == winners[0]))
                == winners[0]
            )
        assert intact, "Uncertain POST cleanup adopted an unrelated creation"
        assert isinstance(failure, AssertionError)
        assert str(failure) == "Creation ownership is ambiguous"
    finally:
        with scenario.engine.begin() as observer:
            observer.execute(delete(Category).where(Category.id.in_(winners)))


@pytest.mark.parametrize("submitted", ["  Food  ", "\tFood\n"])
@pytest.mark.parametrize("lost", [False, True])
def test_post_cleanup_uses_normalized_name_without_changing_request(
    category_http_setup: HTTPSetup,
    monkeypatch: pytest.MonkeyPatch,
    submitted: str,
    lost: bool,
) -> None:
    scenario, pair, client, token = category_http_setup
    real_post, created = client.post, []
    supplied: list[str] = []

    def observe_request(*args: Any, **kwargs: Any) -> httpx.Response:
        supplied.append(kwargs["json"]["name"])
        response: httpx.Response = real_post(*args, **kwargs)
        assert_valid_access(response, expected_status=201)
        created.append(UUID(response.json()["id"]))
        assert response.json()["name"] == "Food"
        if lost:
            raise RuntimeError("Synthetic successful response lost")
        return response

    failure: Exception | None = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(client, "post", observe_request)
            try:
                with reserved_post(
                    scenario,
                    client,
                    pair.a.ledger_id,
                    headers(token, pair.a.subject),
                    name=submitted,
                ) as response:
                    assert not lost and response.status_code == 201
            except Exception as caught:
                failure = caught
        with scenario.engine.connect() as observer:
            remaining = observer.scalar(
                select(Category.id).where(Category.id == created[0])
            )
        cleaned = remaining is None
        assert cleaned, "Normalized creation was not cleaned by exact ID"
        preserved_input = supplied == [submitted]
        assert preserved_input, "Cleanup helper changed the submitted request name"
        if lost:
            assert isinstance(failure, RuntimeError)
        else:
            assert failure is None, "Valid normalized success was rejected"
    finally:
        with scenario.engine.begin() as observer:
            observer.execute(delete(Category).where(Category.id.in_(created)))


@private_state_failures
def test_normalized_reservation_refuses_preexisting_name(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token = category_http_setup
    with scenario.engine.begin() as connection:
        scenario.insert_category(
            connection,
            ledger_id=pair.a.ledger_id,
            name="Food",
            direction_scope="both",
        )
    before = snapshot(scenario)
    with (
        pytest.raises(ValueError, match="Operation name must be absent"),
        reserved_post(
            scenario,
            client,
            pair.a.ledger_id,
            headers(token, pair.a.subject),
            name="  Food  ",
        ),
    ):
        pytest.fail("Normalized existing operation cannot be reserved")
    unchanged(scenario, before)


@private_state_failures
def test_creation_cleanup_refuses_existing_or_unowned_keys(
    category_http_setup: HTTPSetup,
) -> None:
    scenario, pair, client, token = category_http_setup
    name = str(uuid4())
    with scenario.engine.begin() as connection:
        key = scenario.insert_category(
            connection, ledger_id=pair.a.ledger_id, name=name, direction_scope="both"
        )
    before = snapshot(scenario)
    with (
        pytest.raises(ValueError),
        reserved_post(
            scenario,
            client,
            pair.a.ledger_id,
            headers(token, pair.a.subject),
            name=name.upper(),
        ),
    ):
        pytest.fail("Existing index namespace cannot be adopted")
    with (
        pytest.raises(ValueError),
        reserved_post(scenario, client, uuid4(), headers(token, pair.a.subject)),
    ):
        pytest.fail("Unowned ledger cannot grant cleanup ownership")
    unchanged(scenario, before)
    with scenario.engine.connect() as observer:
        assert observer.scalar(select(Category.id).where(Category.id == key)) == key


@pytest.mark.parametrize(
    "defect",
    [
        "same_ledger",
        "foreign_ledger",
        "nonexistent",
        "invalid_id",
        "missing_id",
        "json",
    ],
)
def test_post_cleanup_verifies_response_against_reserved_creation(
    category_http_setup: HTTPSetup,
    monkeypatch: pytest.MonkeyPatch,
    defect: str,
) -> None:
    scenario, pair, client, token = category_http_setup
    with scenario.engine.begin() as connection:
        survivors = [
            scenario.insert_category(
                connection,
                ledger_id=actor.ledger_id,
                name="Unrelated " + str(uuid4()),
                direction_scope="both",
            )
            for actor in (pair.a, pair.b)
        ]
    real_post, name = client.post, str(uuid4())
    sentinel = "private-response-sentinel-" + str(uuid4())

    def wrong_response(*args: Any, **kwargs: Any) -> httpx.Response:
        response = real_post(*args, **kwargs)
        assert_valid_access(response, expected_status=201)
        if defect == "json":
            return httpx.Response(201, content=sentinel)
        payload = (
            {}
            if defect == "missing_id"
            else {
                "id": str(survivors[0])
                if defect == "same_ledger"
                else str(survivors[1])
                if defect == "foreign_ledger"
                else str(uuid4())
                if defect == "nonexistent"
                else sentinel
            }
        )
        return httpx.Response(201, json=payload)

    failure: Exception | None = None
    try:
        with monkeypatch.context() as patch:
            patch.setattr(client, "post", wrong_response)
            try:
                with reserved_post(
                    scenario,
                    client,
                    pair.a.ledger_id,
                    headers(token, pair.a.subject),
                    name=name,
                ):
                    pass
            except Exception as caught:
                failure = caught
        with scenario.engine.connect() as observer:
            retained = set(
                observer.scalars(select(Category.id).where(Category.id.in_(survivors)))
            )
            leftover = observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
        intact = retained == set(survivors)
        assert intact, "Cleanup deleted an unrelated category"
        assert leftover is None, "Cleanup left its reserved creation behind"
        assert isinstance(failure, AssertionError), (
            "Defective creation must fail safely"
        )
        assert str(failure) == "Creation response does not match reserved operation"
        assert failure.__cause__ is None and failure.__suppress_context__
        private_present = sentinel in str(failure)
        assert not private_present, "Creation failure exposed private response input"
    finally:
        # The red control may leave its actual creation behind; never broaden cleanup.
        with scenario.engine.begin() as observer:
            observer.execute(
                delete(Category).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )


@private_state_failures
def test_real_resource_pool_timeout_is_unavailable(
    category_http_setup: HTTPSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi import FastAPI
    from sqlalchemy import create_engine

    import app.categories.http as boundary

    scenario, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    original_engine = client.app.state.provisioning_engine
    engine = create_engine(
        original_engine.url, pool_size=1, max_overflow=0, pool_timeout=0.1
    )
    holders: list[Any] = []
    query = boundary._query_status

    def hold(*args: Any, **kwargs: Any) -> Any:
        result = query(*args, **kwargs)
        holders.append(engine.connect())
        return result

    before = snapshot(scenario)
    try:
        client.app.state.provisioning_engine = engine
        with monkeypatch.context() as patch:
            patch.setattr(boundary, "_query_status", hold)
            response = client.get(
                path(pair.a.ledger_id), headers=headers(token, pair.a.subject)
            )
        assert response.status_code == 503 and response.headers["retry-after"] == "1"
        assert response.json()["error"]["code"] == "category_unavailable"
        unchanged(scenario, before)
    finally:
        for connection in holders:
            connection.close()
        client.app.state.provisioning_engine = original_engine
        engine.dispose()
