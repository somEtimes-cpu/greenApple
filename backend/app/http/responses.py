"""Serialize detached service results at the HTTP publication boundary."""

from collections.abc import Mapping
from typing import Any

from fastapi.responses import Response
from pydantic import BaseModel

from app.http.errors import INTERNAL_ERROR, ApiError


def json_response(
    model: BaseModel,
    *,
    status: int = 200,
    headers: Mapping[str, str] | None = None,
    exclude: dict[str, Any] | None = None,
) -> Response:
    """Keep model wire formatting without revalidation or private failure details."""
    try:
        return Response(
            model.model_dump_json(warnings="error", exclude=exclude).encode("utf-8"),
            status_code=status,
            media_type="application/json",
            headers={"Cache-Control": "no-store", **(headers or {})},
        )
    except Exception:
        raise ApiError(*INTERNAL_ERROR) from None
