import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from _pytest.logging import LogCaptureHandler
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Connection, delete, event, func, select
from starlette.types import Message
from tenant_support import TenantPair, TenantScenario, assert_exact_ids

from app.http import responses as http_responses
from app.http import session as http_session
from app.models import Category

HTTPSetup = tuple[TenantScenario, TenantPair, TestClient, Callable[..., str]]


def assert_ordered_category_ids(
    actual: Iterable[UUID | str], *, expected: Sequence[UUID | str]
) -> None:
    __tracebackhide__ = True
    found = list(actual)
    try:
        assert_exact_ids(found, expected=expected)
    except AssertionError:
        # Do not retain the delegated helper's payload-bearing positional args
        # in pytest's full traceback, even though its exception text is fixed.
        raise AssertionError("ID set or cardinality mismatch") from None
    if [UUID(str(key).strip().lower()) for key in found] != [
        UUID(str(key).strip().lower()) for key in expected
    ]:
        raise AssertionError("Category ID order mismatch") from None


def assert_private_absent(*, values: list[str], forbidden: list[str]) -> None:
    if any(secret in value for value in values for secret in forbidden):
        # Pytest has separate fixture and failure-report log buffers. Scrub both
        # before failing; clearing caplog alone does not clear the report buffer.
        for handler in logging.getLogger().handlers:
            if isinstance(handler, LogCaptureHandler):
                handler.clear()
        raise AssertionError("Private input must not escape") from None


@pytest.fixture
def category_http_setup(
    tenant_scenario: Callable[[], AbstractContextManager[TenantScenario]],
    tenant_client: Callable[..., AbstractContextManager[TestClient]],
    token_for: Callable[..., str],
) -> Iterator[HTTPSetup]:
    with tenant_scenario() as scenario, tenant_client() as client:
        yield (
            scenario,
            scenario.commit_pair(shared_roles=("editor", "viewer")),
            client,
            token_for,
        )


def path(ledger: UUID, category: UUID | str | None = None) -> str:
    return f"/api/v1/ledgers/{ledger}/categories" + (
        f"/{category}" if category is not None else ""
    )


def headers(token_for: Callable[..., str], subject: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + token_for(subject=subject)}


@contextmanager
def reserved_post(
    scenario: TenantScenario,
    client: TestClient,
    ledger: UUID,
    auth: dict[str, str],
    *,
    name: str | None = None,
    **fields: object,
) -> Iterator[httpx.Response]:
    """Capture an operation-specific receipt; an absent name is not ownership."""
    if ledger not in scenario._ledgers:
        raise ValueError("Operation requires this scenario's owned ledger")
    submitted_name = name if name is not None else str(uuid4())
    operation_name = submitted_name.strip()
    with scenario.engine.connect() as observer:
        occupied = observer.scalar(
            select(Category.id).where(
                Category.ledger_id == ledger,
                func.lower(Category.name) == func.lower(operation_name),
            )
        )
    if occupied is not None:
        raise ValueError("Operation name must be absent before creation")
    key: UUID | None = None
    marker = object()
    receipts: list[tuple[int, UUID | None]] = []

    def completed(response: httpx.Response) -> None:
        if (
            response.request.extensions.get("greenapple_category_creation")
            is not marker
        ):
            return
        created: UUID | None = None
        if response.status_code == 201:
            response.read()
            try:
                created = UUID(response.json()["id"])
            except (ValueError, KeyError, TypeError, AttributeError):
                pass
        receipts.append((response.status_code, created))

    hooks = client.event_hooks["response"]
    hooks.append(completed)
    try:
        response = client.post(
            path(ledger),
            headers=auth,
            json={"name": submitted_name, "direction_scope": "both", **fields},
            extensions={"greenapple_category_creation": marker},
        )
        if response.status_code == 201:
            if len(receipts) != 1 or receipts[0][0] != 201 or receipts[0][1] is None:
                raise AssertionError("Creation ownership is ambiguous") from None
            with scenario.engine.connect() as observer:
                key = observer.scalar(
                    select(Category.id).where(
                        Category.id == receipts[0][1],
                        Category.ledger_id == ledger,
                        Category.name == operation_name,
                    )
                )
            try:
                returned = UUID(response.json()["id"])
            except (ValueError, KeyError, TypeError, AttributeError):
                raise AssertionError(
                    "Creation response does not match reserved operation"
                ) from None
            if key is None or returned != key:
                raise AssertionError(
                    "Creation response does not match reserved operation"
                ) from None
        yield response
    finally:
        hooks.remove(completed)
        # The request is finished. Only its captured 201 UUID can authorize a
        # deletion, including when an outer wrapper lost/corrupted the response.
        with scenario.engine.begin() as observer:
            if len(receipts) == 1 and receipts[0][0] == 201 and receipts[0][1]:
                if key is None:
                    key = observer.scalar(
                        select(Category.id).where(
                            Category.id == receipts[0][1],
                            Category.ledger_id == ledger,
                            Category.name == operation_name,
                        )
                    )
                if key is None:
                    raise AssertionError("Creation ownership is ambiguous") from None
                observer.execute(
                    delete(Category).where(
                        Category.id == key, Category.ledger_id == ledger
                    )
                )
            elif len(receipts) == 1 and receipts[0][0] in {
                400,
                401,
                403,
                404,
                409,
                413,
                415,
                422,
            }:
                pass  # Definitive rejection never grants ownership of a winner.
            elif (
                observer.scalar(
                    select(Category.id).where(
                        Category.ledger_id == ledger, Category.name == operation_name
                    )
                )
                is not None
            ):
                raise AssertionError("Creation ownership is ambiguous") from None


def test_real_http_lifecycle(category_http_setup: HTTPSetup) -> None:
    scenario, pair, client, token = category_http_setup
    auth = headers(token, pair.a.subject)
    with reserved_post(
        scenario, client, pair.a.ledger_id, auth, sort_order=-10
    ) as created:
        assert created.status_code == 201
        body = created.json()
        assert "ledger_id" not in body and body["is_active"] and not body["is_system"]
        key = UUID(body["id"])
        listing = client.get(path(pair.a.ledger_id), headers=auth)
        assert listing.status_code == 200
        listed = listing.json()["categories"]
        assert_ordered_category_ids((row["id"] for row in listed), expected=[key])
        same_contents = listed == [body]
        assert same_contents, "Category response contents mismatch"
        patched = client.patch(
            path(pair.a.ledger_id, key),
            headers=auth,
            json={"name": "Renamed", "sort_order": 0},
        )
        assert patched.status_code == 200 and patched.json()["name"] == "Renamed"
        deleted = client.delete(path(pair.a.ledger_id, key), headers=auth)
        assert deleted.status_code == 204 and deleted.content == b""
        empty = client.get(path(pair.a.ledger_id), headers=auth).json()
        assert_ordered_category_ids(
            (row["id"] for row in empty["categories"]), expected=[]
        )
        empty_contract = empty == {"categories": []}
        assert empty_contract, "Deactivated category must not appear in active list"
        assert (
            len(
                client.get(
                    path(pair.a.ledger_id) + "?status=inactive", headers=auth
                ).json()["categories"]
            )
            == 1
        )
        for response in (created, listing, patched, deleted):
            assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
@pytest.mark.parametrize(
    "actor,expected",
    [
        ("missing", 401),
        ("invalid", 401),
        ("malformed", 400),
        ("foreign", 404),
        ("viewer", 403),
    ],
)
def test_authorization_precedes_category_validation(
    category_http_setup: HTTPSetup,
    method: str,
    actor: str,
    expected: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.categories.http as boundary

    scenario, pair, client, token = category_http_setup
    if actor == "viewer" and method == "GET":
        return  # viewer list validation is tested independently below
    ledger = pair.shared_ledger_id if actor == "viewer" else pair.a.ledger_id
    assert ledger is not None
    auth = (
        {}
        if actor == "missing"
        else {"Authorization": "Bearer invalid"}
        if actor == "invalid"
        else {"Authorization": "Bearer"}
        if actor == "malformed"
        else headers(token, pair.b.subject)
    )

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        pytest.fail("Authorization must precede category parsing and resource SQL")

    with monkeypatch.context() as patch:
        patch.setattr(boundary, "_read_body", forbidden)
        patch.setattr(boundary, "_query_status", forbidden)
        patch.setattr(boundary, "path_uuid", forbidden)
        response = client.request(
            method,
            path(ledger, "not-a-uuid")
            if method in {"PATCH", "DELETE"}
            else path(ledger),
            params=[("status", "invalid"), ("status", "all"), ("user_id", "secret")],
            headers={**auth, "Content-Type": "application/json"},
            content=b"x" * 5000,
        )
    assert response.status_code == expected
    assert response.json()["error"]["details"] == {}


@pytest.mark.parametrize(
    "method,query,body,media,expected",
    [
        ("GET", "?status=bad", b"", None, 422),
        ("GET", "?status=all&status=active", b"", None, 422),
        ("GET", "?user_id=x", b"", None, 422),
        ("POST", "?status=all", b"{}", "application/json", 422),
        ("POST", "", b"{}", "text/plain", 415),
        ("POST", "", b"{private-sentinel", "application/json", 422),
        (
            "POST",
            "",
            b'{"name":"Private sentinel","direction_scope":"both",'
            b'"ledger_id":"secret"}',
            "application/json",
            422,
        ),
        ("PATCH", "", b'{"is_active":null}', "application/json", 422),
        ("DELETE", "", b"private-sentinel", None, 422),
    ],
)
def test_safe_validation(
    category_http_setup: HTTPSetup,
    method: str,
    query: str,
    body: bytes,
    media: str | None,
    expected: int,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _, pair, client, token = category_http_setup
    auth = headers(token, pair.a.subject)
    if media:
        auth["Content-Type"] = media
    target = (
        path(pair.a.ledger_id, uuid4())
        if method in {"PATCH", "DELETE"}
        else path(pair.a.ledger_id)
    )
    response = client.request(method, target + query, headers=auth, content=body)
    assert response.status_code == expected
    assert (
        response.json()["error"]["details"] == {}
        and response.headers["cache-control"] == "no-store"
    )
    assert_private_absent(values=[response.text, caplog.text], forbidden=["sentinel"])


def direct_request(
    client: TestClient,
    *,
    target: str,
    auth: dict[str, str],
    chunks: list[bytes],
    method: str = "POST",
    extra_headers: dict[str, str] | None = None,
    forbidden_after: int | None = None,
) -> tuple[int, bytes, int]:
    assert client.portal is not None

    async def call() -> tuple[int, bytes, int]:
        index, sent = 0, []

        async def receive() -> dict[str, Any]:
            nonlocal index
            if forbidden_after is not None and index >= forbidden_after:
                pytest.fail("Oversize/unauthorized request consumed a sentinel chunk")
            chunk = chunks[index] if index < len(chunks) else b""
            index += 1
            return {
                "type": "http.request",
                "body": chunk,
                "more_body": index < len(chunks),
            }

        async def send(message: Message) -> None:
            sent.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": target,
            "raw_path": target.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [
                (k.lower().encode(), v.encode())
                for k, v in {
                    "Content-Type": "application/json",
                    **auth,
                    **(extra_headers or {}),
                }.items()
            ],
            "server": ("testserver", 80),
            "client": ("127.0.0.1", 1),
        }
        await client.app(scope, receive, send)
        return (
            next(m["status"] for m in sent if m["type"] == "http.response.start"),
            b"".join(
                m.get("body", b"") for m in sent if m["type"] == "http.response.body"
            ),
            index,
        )

    return client.portal.call(call)


@pytest.mark.parametrize(
    "size,chunks,declared,expected",
    [
        (4096, "one", None, 201),
        (4097, "one", None, 413),
        (4097, "small", None, 413),
        (4097, "one", "1", 413),
        (4096, "one", "9000", 413),
        (10000, "one", None, 413),
    ],
)
def test_stream_byte_limit_real_auth(
    category_http_setup: HTTPSetup,
    size: int,
    chunks: str,
    declared: str | None,
    expected: int,
) -> None:
    scenario, pair, client, token = category_http_setup
    name = str(uuid4()) + "é"
    data = json.dumps(
        {"name": name, "direction_scope": "both"}, ensure_ascii=False
    ).encode()
    payload = data + b" " * (size - len(data))
    parts = (
        [payload]
        if chunks == "one"
        else [payload[i : i + 64] for i in range(0, len(payload), 64)]
    )
    if expected == 413:
        parts.append(b"sentinel")
    extra = {"Content-Length": declared} if declared else {}
    try:
        status, body, consumed = direct_request(
            client,
            target=path(pair.a.ledger_id),
            auth=headers(token, pair.a.subject),
            chunks=parts,
            extra_headers=extra,
            forbidden_after=len(parts) - 1 if expected == 413 else None,
        )
        assert status == expected, (
            "Actual received byte count must enforce the category body limit"
        )
        if declared == "9000":
            assert consumed == 0
        elif expected == 413:
            assert consumed <= len(parts) - 1
        with scenario.engine.connect() as observer:
            exists = observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
        assert (exists is not None) == (expected == 201)
    finally:
        with scenario.engine.begin() as observer:
            key = observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
            if key is not None:
                observer.execute(
                    delete(Category).where(
                        Category.id == key, Category.ledger_id == pair.a.ledger_id
                    )
                )


def test_unauthorized_stream_and_delete_stop_early(
    category_http_setup: HTTPSetup,
) -> None:
    _, pair, client, token = category_http_setup
    status, _, consumed = direct_request(
        client,
        target=path(pair.a.ledger_id),
        auth={},
        chunks=[b"x" * 5000],
        forbidden_after=0,
    )
    assert status == 401 and consumed == 0
    status, _, consumed = direct_request(
        client,
        target=path(pair.a.ledger_id, uuid4()),
        auth=headers(token, pair.a.subject),
        method="DELETE",
        chunks=[b"", b"private", b"sentinel"],
        forbidden_after=2,
    )
    assert status == 422 and consumed == 2


def test_large_decimal_content_length_remains_bounded(
    category_http_setup: HTTPSetup,
) -> None:
    _, pair, client, token = category_http_setup
    status, _, consumed = direct_request(
        client,
        target=path(pair.a.ledger_id),
        auth=headers(token, pair.a.subject),
        chunks=[b"{}"],
        extra_headers={"Content-Length": "9" * 5000},
        forbidden_after=0,
    )
    assert status == 413 and consumed == 0


def test_openapi_has_explicit_nonnull_contracts(category_http_setup: HTTPSetup) -> None:
    _, _, client, _ = category_http_setup
    document = client.get("/openapi.json").json()
    collection = document["paths"]["/api/v1/ledgers/{ledger_id}/categories"]
    item = document["paths"]["/api/v1/ledgers/{ledger_id}/categories/{category_id}"]
    assert collection["post"]["requestBody"]["required"]
    assert (
        "413" in collection["post"]["responses"] and "415" in item["patch"]["responses"]
    )
    assert "content" not in item["delete"]["responses"]["204"]
    schema = item["patch"]["requestBody"]["content"]["application/json"]["schema"]
    assert all("anyOf" not in value for value in schema["properties"].values())
    for route, operations in (
        (collection, ("get", "post")),
        (item, ("patch", "delete")),
    ):
        for method in operations:
            parameters = {
                value["name"]: value
                for value in route[method]["parameters"]
                if value["in"] == "path"
            }
            expected = {"ledger_id", "category_id"} if route is item else {"ledger_id"}
            assert set(parameters) == expected
            assert all(value["required"] for value in parameters.values())
            if route is item:
                target = parameters["category_id"]["schema"]
                assert target["type"] == "string" and target["format"] == "uuid"


@pytest.mark.parametrize("channel", ["response", "log", "commit"])
def test_privacy_assertion_failure_output_is_sanitized(
    tmp_path: Path, channel: str
) -> None:
    """Exercise pytest rewriting/reporting, not merely str(AssertionError)."""
    sentinel = "private-sentinel-" + str(uuid4())
    source = tmp_path / "test_disclosure_control.py"
    source.write_text(
        "import os\n"
        "import logging\n"
        "from types import SimpleNamespace\n"
        "from uuid import uuid4\n"
        "import httpx\n"
        "from test_category_http import test_safe_validation as check\n"
        "def test_disclosure(caplog):\n"
        "    secret = os.environ['GREENAPPLE_ASSERTION_SENTINEL']\n"
        "    channel = os.environ['GREENAPPLE_ASSERTION_CHANNEL']\n"
        "    if channel == 'commit':\n"
        "        from test_category_http import assert_private_absent\n"
        "        assert_private_absent(values=[secret], forbidden=['sentinel'])\n"
        "        return\n"
        "    response = httpx.Response(422, json={'error': {'details': {}},\n"
        "        'private': secret if channel == 'response' else 'safe'},\n"
        "        headers={'Cache-Control': 'no-store'})\n"
        "    client = SimpleNamespace(request=lambda *a, **kw: response)\n"
        "    pair = SimpleNamespace(a=SimpleNamespace(subject='synthetic',\n"
        "        ledger_id=uuid4()))\n"
        "    if channel == 'log':\n"
        "        logging.getLogger('privacy.control').warning('%s', secret)\n"
        "    check((None, pair, client, lambda **kw: 'synthetic'),\n"
        "        'POST', '', b'{}', 'application/json', 422, caplog)\n"
    )
    environment = {
        **os.environ,
        "PYTHONPATH": str(Path(__file__).parent.resolve()),
        "GREENAPPLE_ASSERTION_SENTINEL": sentinel,
        "GREENAPPLE_ASSERTION_CHANNEL": channel,
    }
    artifact = tmp_path / "failure.xml"
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                str(source),
                "-q",
                "--tb=long",
                "--junitxml=" + str(artifact),
            ],
            cwd=tmp_path,
            env=environment,
            capture_output=True,
            text=True,
            timeout=20,
        )
        output = result.stdout + result.stderr + artifact.read_text()
    finally:
        # Even a deliberately failing privacy control must retain no raw report.
        artifact.unlink(missing_ok=True)
    private_present = sentinel in output
    assert not private_present, "Privacy control retained private failure output"
    assert result.returncode == 1 and "Private input must not escape" in output


@pytest.mark.parametrize(
    "target_kind", ["ledger", "category", "query", "oversize", "compression"]
)
def test_invalid_requests_never_open_category_transaction(
    category_http_setup: HTTPSetup, target_kind: str
) -> None:
    _, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    checkouts: list[bool] = []
    engine = client.app.state.provisioning_engine

    def checkout(*args: Any) -> None:
        checkouts.append(True)

    event.listen(engine, "checkout", checkout)
    try:
        auth = {**headers(token, pair.a.subject), "Content-Type": "application/json"}
        target = (
            path(pair.a.ledger_id, "{" + str(uuid4()) + "}")
            if target_kind == "category"
            else path(pair.a.ledger_id)
        )
        if target_kind == "ledger":
            target = "/api/v1/ledgers/not-a-uuid/categories"
        if target_kind == "query":
            target += "?status=all&status=all"
        if target_kind == "compression":
            auth["Content-Encoding"] = "gzip"
        response = client.request(
            "PATCH"
            if target_kind == "category"
            else "GET"
            if target_kind in {"ledger", "query"}
            else "POST",
            target,
            headers=auth,
            content=b"x" * 4097 if target_kind == "oversize" else b"{}",
        )
        expected = {
            "ledger": 404,
            "category": 404,
            "query": 422,
            "oversize": 413,
            "compression": 415,
        }[target_kind]
        assert response.status_code == expected
        assert len(checkouts) == (0 if target_kind == "ledger" else 1), (
            "Invalid category input permits only the preceding membership transaction"
        )
    finally:
        event.remove(engine, "checkout", checkout)


def test_cancellation_is_not_converted_to_500(
    category_http_setup: HTTPSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from starlette.requests import Request

    import app.categories.http as boundary

    _, _, client, _ = category_http_setup

    async def cancelled(*args: Any, **kwargs: Any) -> Any:
        raise asyncio.CancelledError

    async def check() -> None:
        with pytest.raises(asyncio.CancelledError):
            await boundary._run(
                Request({"type": "http", "app": client.app}), lambda session: b"unused"
            )

    with monkeypatch.context() as patch:
        patch.setattr(http_session, "run_in_threadpool", cancelled)
        assert client.portal is not None
        client.portal.call(check)


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH", "DELETE"])
@pytest.mark.parametrize("failure", ["none", "before", "after"])
def test_http_success_construction_and_emission_follow_commit(
    category_http_setup: HTTPSetup,
    method: str,
    failure: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import psycopg
    from sqlalchemy.exc import DBAPIError

    import app.categories.http as boundary
    from app.categories.contracts import CategoryListResponse, CategoryResponse

    scenario, pair, client, token = category_http_setup
    assert isinstance(client.app, FastAPI)
    engine = client.app.state.provisioning_engine
    with scenario.engine.begin() as connection:
        key = scenario.insert_category(
            connection,
            ledger_id=pair.a.ledger_id,
            name="Gated existing",
            direction_scope="both",
        )
    name = str(uuid4())
    payload = (
        json.dumps(
            {"name": name, "direction_scope": "both"}
            if method == "POST"
            else {"name": "Changed"}
        ).encode()
        if method in {"POST", "PATCH"}
        else b""
    )
    prepared, entered, release = threading.Event(), threading.Event(), threading.Event()
    local = threading.local()
    real_commit, response = engine.dialect.do_commit, getattr(boundary, "Response")
    successes: list[int] = []
    sent: list[dict[str, Any]] = []

    def mark(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: Any,
        executemany: bool,
    ) -> None:
        if statement.startswith(
            ("SELECT categories", "INSERT INTO categories", "UPDATE categories")
        ):
            local.category = True
            if method == "DELETE":
                prepared.set()

    def commit(connection: Any) -> None:
        if getattr(local, "category", False):
            local.category = False
            assert prepared.is_set(), (
                "Commit gate must follow DTO preparation or completed DELETE SQL"
            )
            entered.set()
            assert release.wait(5)
            if failure == "before":
                raise RuntimeError("private-commit-sentinel")
            real_commit(connection)
            if failure == "after":
                raise DBAPIError(
                    None,
                    None,
                    psycopg.OperationalError("private-commit-sentinel"),
                    connection_invalidated=True,
                )
        else:
            real_commit(connection)

    def constructor(*args: Any, **kwargs: Any) -> Any:
        successes.append(kwargs.get("status_code", 200))
        assert release.is_set(), (
            "Success Response construction must follow commit completion"
        )
        return response(*args, **kwargs)

    async def request() -> None:
        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": payload, "more_body": False}

        async def send(message: Message) -> None:
            sent.append(dict(message))

        target = (
            path(pair.a.ledger_id, key)
            if method in {"PATCH", "DELETE"}
            else path(pair.a.ledger_id)
        )
        await client.app(
            {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": target,
                "raw_path": target.encode(),
                "root_path": "",
                "query_string": b"",
                "headers": [
                    (k.lower().encode(), v.encode())
                    for k, v in {
                        **headers(token, pair.a.subject),
                        "Content-Type": "application/json",
                    }.items()
                ],
                "server": ("testserver", 80),
                "client": ("127.0.0.1", 1),
            },
            receive,
            send,
        )

    event.listen(engine, "after_cursor_execute", mark)
    try:
        with (
            monkeypatch.context() as patch,
            ThreadPoolExecutor(max_workers=1) as workers,
        ):
            for model in (CategoryResponse, CategoryListResponse):
                hook_method = (
                    "model_validate" if model is CategoryResponse else "__init__"
                )
                real = getattr(model, hook_method)

                def materialize(*args: Any, _real: Any = real, **kwargs: Any) -> Any:
                    result = _real(*args, **kwargs)
                    prepared.set()
                    return result

                patch.setattr(model, hook_method, materialize)
            patch.setattr(engine.dialect, "do_commit", commit)
            patch.setattr(boundary, "Response", constructor)
            patch.setattr(http_responses, "Response", constructor)
            assert client.portal is not None
            future = workers.submit(client.portal.call, request)
            try:
                assert entered.wait(5)
                assert not successes and not sent and not future.done(), (
                    "Prepared private data cannot become HTTP success before commit"
                )
            finally:
                release.set()
            future.result(timeout=5)
        starts = [m["status"] for m in sent if m["type"] == "http.response.start"]
        expected = (
            (201 if method == "POST" else 204 if method == "DELETE" else 200)
            if failure == "none"
            else 500
            if failure == "before"
            else 503
        )
        assert starts == [expected]
        if failure != "none":
            assert not successes, (
                "Failed or uncertain commit must not construct a success Response"
            )
            output = b"".join(m.get("body", b"") for m in sent)
            assert_private_absent(
                values=[output.decode(errors="replace")],
                forbidden=["sentinel", "Gated existing"],
            )
        with scenario.engine.connect() as observer:
            row = observer.execute(
                select(Category.name, Category.is_active).where(Category.id == key)
            ).one()
            exists = observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
        committed = failure != "before"
        if method == "POST":
            assert (exists is not None) == committed
        elif method == "PATCH":
            assert (row.name == "Changed") == committed
        elif method == "DELETE":
            assert row.is_active is not committed
    finally:
        event.remove(engine, "after_cursor_execute", mark)
        with scenario.engine.begin() as observer:
            created = observer.scalar(
                select(Category.id).where(
                    Category.ledger_id == pair.a.ledger_id, Category.name == name
                )
            )
            if created:
                observer.execute(
                    delete(Category).where(
                        Category.id == created, Category.ledger_id == pair.a.ledger_id
                    )
                )
