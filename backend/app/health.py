"""Bounded readiness probe; dependency failures never become public diagnostics."""

import asyncio
import os

from fastapi import Request
from fastapi.responses import JSONResponse
from psycopg import AsyncConnection
from redis.asyncio import Redis
from sqlalchemy.engine import make_url

from app.provisioning.settings import ProvisioningSettings


async def ready(request: Request) -> JSONResponse:
    try:
        async with asyncio.timeout(3):
            settings: ProvisioningSettings = request.app.state.provisioning_settings
            url = make_url(settings.database_url.get_secret_value())
            conninfo = url.set(drivername="postgresql").render_as_string(
                hide_password=False
            )
            async with await AsyncConnection.connect(
                conninfo, connect_timeout=2, autocommit=True
            ):
                # Authentication probes the DB without unbounded query cancellation.
                pass
            async with Redis.from_url(
                os.environ["REDIS_URL"], socket_connect_timeout=1, socket_timeout=1
            ) as redis:
                if not await redis.ping():
                    raise RuntimeError
    except Exception:
        return JSONResponse(
            {"status": "unavailable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})
