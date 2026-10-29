"""Run the shared backend package as an RQ worker, including delayed retries."""

import logging

from rq import Worker
from rq.serializers import JSONSerializer

from app.decision_shadow.client import DecisionSettings
from app.extraction.ocr import create_ocr_provider
from app.jobs.queue import evidence_queue, redis_connection
from app.proposals.semantic import create_semantic_provider


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        create_semantic_provider()
        create_ocr_provider()
        DecisionSettings.from_environment()
        with redis_connection() as connection:
            Worker(
                [evidence_queue(connection)],
                connection=connection,
                serializer=JSONSerializer,
            ).work(with_scheduler=True)
    except Exception:
        logging.getLogger(__name__).error('{"event":"evidence_worker_unavailable"}')
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
