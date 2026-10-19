"""ID-only preprocessing enqueue boundary, called after upload commit."""

import os
from uuid import UUID

from redis import Redis
from rq import Queue
from rq.exceptions import DuplicateJobError, NoSuchJobError
from rq.job import Job, JobStatus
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


def enqueue_preprocess_evidence(
    *, ledger_id: UUID, bundle_id: UUID, run_id: UUID
) -> bool:
    """Ensure one delivery per durable DB run; False means a terminal RQ job."""
    with redis_connection() as connection:
        queue = evidence_queue(connection)
        job_id = f"evidence-{bundle_id}-{run_id}"
        existing: Job | None
        try:
            # Queue.fetch_job removes missing IDs and can erase a concurrent enqueue.
            existing = queue.job_class.fetch(
                job_id, connection=queue.connection, serializer=queue.serializer
            )
        except NoSuchJobError:
            existing = None
        if existing is not None and existing.origin == queue.name:
            return existing.get_status(refresh=True) not in {
                JobStatus.FINISHED,
                JobStatus.FAILED,
                JobStatus.STOPPED,
                JobStatus.CANCELED,
            }
        try:
            queue.enqueue(
                "app.jobs.evidence.preprocess_evidence",
                str(ledger_id),
                str(bundle_id),
                str(run_id),
                job_id=job_id,
                unique=True,
                job_timeout=1200,
                result_ttl=3600,
                failure_ttl=7 * 86400,
            )
        except DuplicateJobError:
            pass
        return True
