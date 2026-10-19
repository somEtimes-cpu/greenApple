"""ID-only preprocessing enqueue boundary, called after upload commit."""

import os
from uuid import UUID

from redis import Redis
from rq import Queue
from rq.serializers import JSONSerializer


def redis_connection() -> Redis:
    try:
        return Redis.from_url(
            os.environ["REDIS_URL"], socket_connect_timeout=2, socket_timeout=5
        )
    except (KeyError, ValueError):
        raise ValueError("Invalid queue configuration") from None


def evidence_queue(connection: Redis) -> Queue:
    return Queue("evidence", connection=connection, serializer=JSONSerializer)


def enqueue_preprocess_evidence(*, ledger_id: UUID, bundle_id: UUID) -> None:
    with redis_connection() as connection:
        evidence_queue(connection).enqueue(
            "app.jobs.evidence.preprocess_evidence",
            str(ledger_id),
            str(bundle_id),
            job_timeout=1200,
            result_ttl=3600,
            failure_ttl=7 * 86400,
        )
