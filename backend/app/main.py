"""Application entrypoint and dependency-free liveness probe."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="Personal Expense Intelligence")


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


@app.get("/health/live", response_model=LivenessResponse)
def live() -> LivenessResponse:
    return LivenessResponse()
