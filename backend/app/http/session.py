"""One worker owns each session until cleanup finishes, before HTTP publication."""

from collections.abc import Callable
from typing import cast

from fastapi import Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.http.errors import ErrorMap, mapped_error


async def run_in_session[T](
    request: Request, operation: Callable[[Session], T], error_map: ErrorMap
) -> T:
    """Publish results only after the worker and session have both unwound."""

    def worker() -> T:
        with Session(cast(Engine, request.app.state.provisioning_engine)) as session:
            return operation(session)

    try:
        return await run_in_threadpool(worker)
    except Exception as error:
        failure = mapped_error(error, error_map)
    # BaseException cancellation deliberately propagates without public mapping.
    raise failure from None
