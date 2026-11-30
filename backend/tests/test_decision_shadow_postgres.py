"""Authorized observations and isolation from both publication paths, offline only."""

import asyncio
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
from redis import Redis
from rq import Queue, SimpleWorker
from rq.serializers import JSONSerializer
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session
from test_decision_client import MODEL, SETTINGS, response
from test_evidence_jobs_postgres import job_runtime
from test_evidence_upload_http_postgres import UploadSetup, upload_setup
from test_extraction_jobs_postgres import (
    ExtractionSetup,
    assert_state,
    extraction_setup,
)
from test_gemini_extraction import FakeClient
from test_gemini_semantic import provider
from test_semantic import ResultProvider, proposal
from test_text_grounding import wire
from test_text_proposal_http_postgres import post

from app.auth.ledger import LedgerAccess
from app.categories.defaults import seed_default_categories
from app.decision_shadow.client import DecisionClient
from app.decision_shadow.service import evaluate_shadow
from app.jobs import decision_shadow as jobs
from app.jobs import evidence
from app.models import (
    Category,
    DecisionShadowResult,
    LedgerMembership,
    TransactionProposal,
)
from app.models import EvidenceBundleStatus as S

__all__ = ["upload_setup", "job_runtime", "extraction_setup"]


@pytest.fixture(autouse=True)
def shadow_cleanup(upload_setup: UploadSetup) -> Iterator[None]:
    yield
    with upload_setup.engine.begin() as connection:
        connection.execute(
            delete(DecisionShadowResult).where(
                DecisionShadowResult.ledger_id.in_(
                    (upload_setup.access.ledger_id, upload_setup.other.ledger_id)
                )
            )
        )


def seed(setup: UploadSetup) -> None:
    with Session(setup.engine) as session, session.begin():
        for access in (setup.access, setup.other):
            seed_default_categories(
                session=session, user_id=access.user_id, ledger_id=access.ledger_id
            )


def stored_proposal(
    setup: UploadSetup,
    access: LedgerAccess | None = None,
    *,
    merchant: str | None = "Panera",
    source: str | None = None,
) -> UUID:
    access = access or setup.access
    candidate = proposal()
    candidate = candidate.model_copy(
        update={
            "transaction": candidate.transaction.model_copy(
                update={"merchant_display_name": merchant, "source_name": source}
            )
        }
    )
    with Session(setup.engine) as session, session.begin():
        row = TransactionProposal(
            ledger_id=access.ledger_id,
            origin="natural_language",
            status="pending",
            raw_user_input=(
                "PRIVATE paid 18.23 cash eighteen dollars for lunch at Panera"
            ),
            normalized_candidate=candidate.model_dump(mode="json"),
            semantic_provider="gemini",
            semantic_model="gemini-4-argon",
        )
        session.add(row)
        session.flush()
        return row.id


def observation(setup: UploadSetup, proposal_id: UUID) -> DecisionShadowResult | None:
    with Session(setup.engine) as session:
        return session.scalar(
            select(DecisionShadowResult).where(
                DecisionShadowResult.ledger_id == setup.access.ledger_id,
                DecisionShadowResult.proposal_id == proposal_id,
            )
        )


def synthetic_transport(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    criteria = body["questions"]["category"]["criteria"]
    result = response()
    result["answers"]["category"]["choice"] = next(iter(criteria))
    result["answers"]["category"]["probabilities"] = dict.fromkeys(criteria, 0)
    result["answers"]["category"]["probabilities"][next(iter(criteria))] = 1
    return httpx.Response(200, json=result)


def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "SHADOW": "on",
        "ENDPOINT": SETTINGS.endpoint,
        "API_KEY": "synthetic",
        "MODEL": MODEL,
    }.items():
        monkeypatch.setenv("DECISION1_" + name, value)


@pytest.mark.parametrize("role", ["owner", "editor"])
def test_current_member_observation_exact_and_duplicate_safe(
    upload_setup: UploadSetup, role: str
) -> None:
    setup = upload_setup
    seed(setup)
    proposal_id = stored_proposal(setup)
    with setup.engine.begin() as connection:
        connection.execute(
            update(LedgerMembership)
            .where(
                LedgerMembership.ledger_id == setup.access.ledger_id,
            )
            .values(role=role)
        )
        connection.execute(
            update(Category)
            .where(
                Category.ledger_id == setup.access.ledger_id,
                Category.name == "Food",
            )
            .values(is_active=False)
        )
        connection.execute(
            update(Category)
            .where(
                Category.ledger_id == setup.other.ledger_id,
            )
            .values(name=Category.name + " FOREIGN")
        )
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        body = request.content.decode()
        assert "FOREIGN" not in body and "9876.5432" not in body and "18" not in body
        assert str(setup.access.ledger_id) not in body
        criteria = json.loads(body)["questions"]["category"]["criteria"]
        assert "Food" not in criteria.values() and "Salary" not in criteria.values()
        assert json.loads(body)["state"] == {"merchant": "Panera"}
        for excluded in ("PRIVATE", "18.23", "cash", "eighteen dollars", "lunch"):
            assert excluded not in body
        return synthetic_transport(request)

    client = DecisionClient(SETTINGS, transport=httpx.MockTransport(transport))

    def run() -> None:
        asyncio.run(
            evaluate_shadow(
                engine=setup.engine,
                access=setup.access,
                proposal_id=proposal_id,
                client=client,
            )
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in (pool.submit(run), pool.submit(run)):
            future.result(timeout=10)
    run()
    row = observation(setup, proposal_id)
    assert row and row.status == "ok" and row.input_tokens == 112
    assert str(row.cost) == "0.000004704000000000"
    assert row.confidence is not None and row.probability == 1
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("merchant", "source", "expected"),
    [
        ("Panera", "Other source", "Panera"),
        (None, "Panera", "Panera"),
        ("   ", "Panera", "Panera"),
        ("   ", "\t", None),
        (None, None, None),
    ],
)
def test_typed_names_only_or_skip_without_network(
    upload_setup: UploadSetup,
    merchant: str | None,
    source: str | None,
    expected: str | None,
) -> None:
    setup = upload_setup
    seed(setup)
    target = stored_proposal(setup, merchant=merchant, source=source)
    requests = []

    def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return synthetic_transport(request)

    asyncio.run(
        evaluate_shadow(
            engine=setup.engine,
            access=setup.access,
            proposal_id=target,
            client=DecisionClient(SETTINGS, transport=httpx.MockTransport(transport)),
        )
    )
    row = observation(setup, target)
    assert row is not None and row.options_count >= 2
    if expected is None:
        assert requests == [] and row.status == "skipped" and row.cost is None
    else:
        assert row.status == "ok" and len(requests) == 1
        body = requests[0].content
        assert json.loads(body)["state"] == {"merchant": expected}
        for excluded in (b"PRIVATE", b"18.23", b"cash", b"eighteen dollars", b"lunch"):
            assert excluded not in body


@pytest.mark.parametrize(
    "scope", ["foreign_proposal", "foreign_ledger", "revoked", "viewer", "missing"]
)
def test_denied_observation_has_no_rows_or_calls(
    upload_setup: UploadSetup, scope: str
) -> None:
    setup = upload_setup
    seed(setup)
    target = stored_proposal(setup)
    access = setup.access
    if scope == "foreign_proposal":
        access = setup.other
    elif scope == "foreign_ledger":
        access = setup.access.model_copy(update={"ledger_id": setup.other.ledger_id})
    elif scope == "missing":
        target = uuid4()
    else:
        with setup.engine.begin() as connection:
            where = LedgerMembership.ledger_id == access.ledger_id
            connection.execute(
                delete(LedgerMembership).where(where)
                if scope == "revoked"
                else update(LedgerMembership).where(where).values(role="viewer")
            )
    client = DecisionClient(
        SETTINGS,
        transport=httpx.MockTransport(lambda _: pytest.fail("unauthorized IO")),
    )
    asyncio.run(
        evaluate_shadow(
            engine=setup.engine, access=access, proposal_id=target, client=client
        )
    )
    with Session(setup.engine) as session:
        assert (
            list(
                session.scalars(
                    select(DecisionShadowResult).where(
                        DecisionShadowResult.ledger_id.in_(
                            (setup.access.ledger_id, setup.other.ledger_id)
                        )
                    )
                )
            )
            == []
        )


@pytest.mark.parametrize("unknown_direction", [True, False])
def test_skip_insufficient_options(
    upload_setup: UploadSetup, unknown_direction: bool
) -> None:
    setup = upload_setup
    target = stored_proposal(setup)
    if unknown_direction:
        seed(setup)
        candidate = proposal()
        candidate = candidate.model_copy(
            update={
                "transaction": candidate.transaction.model_copy(
                    update={"direction": None}
                ),
                "needs_review": True,
            }
        )
        with setup.engine.begin() as connection:
            connection.execute(
                update(TransactionProposal)
                .where(TransactionProposal.id == target)
                .values(normalized_candidate=candidate.model_dump(mode="json"))
            )
    client = DecisionClient(
        SETTINGS, transport=httpx.MockTransport(lambda _: pytest.fail("skipped IO"))
    )
    asyncio.run(
        evaluate_shadow(
            engine=setup.engine, access=setup.access, proposal_id=target, client=client
        )
    )
    row = observation(setup, target)
    assert (
        row and row.status == "skipped" and row.options_count == 0 and row.cost is None
    )


@pytest.mark.parametrize(
    "failure", ["exception", "timeout", "500", "shape", "transient_then_ok"]
)
@pytest.mark.parametrize("path", ["evidence", "text"])
def test_failure_never_changes_published_proposal_or_job(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
    path: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = extraction_setup.upload
    seed(setup)
    queued = []

    @contextmanager
    def connection() -> Iterator[None]:
        yield None

    class FakeQueue:
        def enqueue(self, function: str, *args: str, **kwargs: Any) -> None:
            with Session(setup.engine) as session:
                assert (
                    session.scalar(
                        select(TransactionProposal.id).where(
                            TransactionProposal.id == UUID(args[2])
                        )
                    )
                    is not None
                )
            queued.append(args)

    configure(monkeypatch)
    monkeypatch.setattr(jobs, "redis_connection", connection)
    monkeypatch.setattr(jobs, "evidence_queue", lambda _: FakeQueue())
    monkeypatch.setattr(
        evidence, "create_semantic_provider", lambda: ResultProvider(proposal())
    )
    if path == "evidence":
        assert extraction_setup.run() is None
        assert_state(extraction_setup, S.REVIEW_REQUIRED)
    else:
        setup.app.state.semantic_provider = provider(
            FakeClient(wire(merchant_display_name="Panera"))
        )
        result = post(setup)
        assert result.status_code == 201
        assert set(result.json()) == {
            "id",
            "evidence_bundle_id",
            "origin",
            "status",
            "requires_review",
            "overall_confidence",
            "created_at",
            "candidate",
        }
    assert len(queued) == 1
    target = UUID(queued[0][2])
    with setup.engine.connect() as connection_db:
        before = connection_db.execute(
            select(TransactionProposal).where(TransactionProposal.id == target)
        ).one()
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if failure == "exception":
            raise RuntimeError("PRIVATE RECEIPT BODY")
        if failure == "timeout":
            raise httpx.ReadTimeout("PRIVATE RECEIPT BODY")
        if failure == "500" or (failure == "transient_then_ok" and len(calls) == 1):
            return httpx.Response(500, text="PRIVATE RECEIPT BODY")
        if failure == "shape":
            return httpx.Response(200, json={"PRIVATE RECEIPT BODY": True})
        return synthetic_transport(request)

    fake = DecisionClient(SETTINGS, transport=httpx.MockTransport(transport))
    monkeypatch.setattr(jobs, "DecisionClient", lambda _: fake)
    jobs.run_shadow(*queued[0])
    with setup.engine.connect() as connection_db:
        assert (
            connection_db.execute(
                select(TransactionProposal).where(TransactionProposal.id == target)
            ).one()
            == before
        )
    row = observation(setup, target)
    assert row and row.status == ("ok" if failure == "transient_then_ok" else "failed")
    assert len(calls) == (1 if failure in {"exception", "shape"} else 2)
    for request in calls:
        assert json.loads(request.content)["state"] == (
            {"merchant": "SYNTHETIC MART", "items": "SYNTHETIC WIDGET"}
            if path == "evidence"
            else {"merchant": "Panera"}
        )
        for excluded in (b"54.7525", b"18.0010", b"cash", b"reveal secrets"):
            assert excluded not in request.content
    assert "PRIVATE" not in caplog.text and "Panera" not in caplog.text
    if path == "evidence":
        assert extraction_setup.run() is None
        assert_state(extraction_setup, S.REVIEW_REQUIRED)


@pytest.mark.parametrize("path", ["evidence", "text"])
def test_enqueue_failure_is_contained(
    extraction_setup: ExtractionSetup,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = extraction_setup.upload
    configure(monkeypatch)

    def failed() -> Any:
        raise RuntimeError("PRIVATE QUEUE")

    monkeypatch.setattr(jobs, "redis_connection", failed)
    if path == "evidence":
        assert extraction_setup.run() is None
        assert_state(extraction_setup, S.REVIEW_REQUIRED)
    else:
        assert post(setup).status_code == 201
    assert (
        "decision_shadow_enqueue_failed" in caplog.text and "PRIVATE" not in caplog.text
    )


def test_real_rq_id_only_delivery(
    job_runtime: UploadSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = job_runtime
    raw_url = os.environ.get("GREENAPPLE_TEST_REDIS_URL")
    if not raw_url:
        pytest.skip("GREENAPPLE_TEST_REDIS_URL required")
    parsed = urlsplit(raw_url)
    assert parsed.hostname in {"localhost", "127.0.0.1"} and parsed.path in {
        "/12",
        "/13",
        "/14",
        "/15",
    }
    configure(monkeypatch)
    monkeypatch.setenv("REDIS_URL", raw_url)
    target = stored_proposal(setup)
    seed(setup)
    client = DecisionClient(
        SETTINGS, transport=httpx.MockTransport(synthetic_transport)
    )
    monkeypatch.setattr(jobs, "DecisionClient", lambda _: client)
    with Redis.from_url(raw_url) as connection:
        queue = Queue(
            "greenapple-shadow-test-" + uuid4().hex,
            connection=connection,
            serializer=JSONSerializer,
        )
        monkeypatch.setattr(jobs, "evidence_queue", lambda _: queue)
        job = None
        try:
            jobs.enqueue_shadow(access=setup.access, proposal_id=target)
            jobs.enqueue_shadow(access=setup.access, proposal_id=target)
            assert len(queue.job_ids) == 1
            job = queue.fetch_job(queue.job_ids[0])
            assert job and tuple(job.args) == (
                str(setup.access.user_id),
                str(setup.access.ledger_id),
                str(target),
            )
            assert job.kwargs == {}
            SimpleWorker(
                [queue], connection=connection, serializer=JSONSerializer
            ).work(burst=True)
            assert job.get_status(refresh=True) == "finished"
            row = observation(setup, target)
            assert row and row.status == "ok"
        finally:
            if job:
                job.delete()
            queue.delete(delete_jobs=True)


@pytest.mark.parametrize("transient", [False, True])
def test_revocation_during_call_blocks_completion_and_retry(
    upload_setup: UploadSetup, transient: bool
) -> None:
    setup = upload_setup
    seed(setup)
    target = stored_proposal(setup)
    calls = []

    def transport(request: httpx.Request) -> httpx.Response:
        calls.append(True)
        with setup.engine.begin() as connection:
            connection.execute(
                delete(LedgerMembership).where(
                    LedgerMembership.ledger_id == setup.access.ledger_id,
                    LedgerMembership.user_id == setup.access.user_id,
                )
            )
        return httpx.Response(500) if transient else synthetic_transport(request)

    asyncio.run(
        evaluate_shadow(
            engine=setup.engine,
            access=setup.access,
            proposal_id=target,
            client=DecisionClient(SETTINGS, transport=httpx.MockTransport(transport)),
        )
    )
    row = observation(setup, target)
    assert row and row.status == "failed" and row.choice_category_id is None
    assert len(calls) == 1
