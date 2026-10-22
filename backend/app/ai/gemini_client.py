"""Shared direct-Google transport and inert JSON response boundary."""

import logging
from typing import Any

from google import genai
from google.genai import types
from google.genai.client import DebugConfig
from pydantic import BaseModel


def provider_schema(model: type[BaseModel]) -> dict[str, object]:
    """Keep the provider's supported shape; Pydantic enforces every constraint."""

    def structural(schema: dict[str, Any]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in schema.items():
            if key in {"properties", "$defs"}:
                result[key] = {name: structural(child) for name, child in value.items()}
            elif key == "items":
                result[key] = structural(value)
            elif key == "anyOf":
                result[key] = [structural(child) for child in value]
            elif key == "const":
                result["enum"] = [value]
            elif key in {"type", "required", "enum", "$ref", "description"}:
                result[key] = value
        return result

    return structural(model.model_json_schema(mode="serialization"))


def silence_sdk_logs() -> None:
    # SDK diagnostics can include private responses; applies in API and RQ workers.
    for name in ("google_genai", "google.genai", "httpx", "httpcore"):
        logger = logging.getLogger(name)
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False


def json_config(
    *, instructions: str, schema: dict[str, object], max_output_tokens: int
) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=instructions,
        response_mime_type="application/json",
        response_json_schema=schema,
        max_output_tokens=max_output_tokens,
        candidate_count=1,
        tools=None,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.NONE
            )
        ),
    )


async def generate_content(
    *,
    api_key: str,
    model: str,
    contents: types.Content,
    config: types.GenerateContentConfig,
    client: genai.Client | None,
) -> types.GenerateContentResponse:
    owned_client = client or genai.Client(
        api_key=api_key,
        vertexai=False,
        debug_config=DebugConfig(
            client_mode=None, replays_directory=None, replay_id=None
        ),
        http_options=types.HttpOptions(
            base_url="https://generativelanguage.googleapis.com",
            api_version="v1beta",
            timeout=50_000,
            retry_options=types.HttpRetryOptions(attempts=1),
            client_args={"trust_env": False, "follow_redirects": False},
            async_client_args={
                "trust_env": False,
                "follow_redirects": False,
            },
        ),
    )
    try:
        return await owned_client.aio.models.generate_content(
            model=model,
            contents=contents,
            config=config,
        )
    finally:
        if client is None:
            try:
                await owned_client.aio.aclose()
            finally:
                owned_client.close()


def response_text(response: types.GenerateContentResponse) -> str:
    candidates = response.candidates
    if (
        not candidates
        or len(candidates) != 1
        or candidates[0].finish_reason != types.FinishReason.STOP
    ):
        raise ValueError
    content = candidates[0].content
    if content is None or not content.parts:
        raise ValueError
    text = ""
    for part in content.parts:
        if part.thought:
            continue
        if part.text is None or set(part.model_dump(exclude_none=True)) - {
            "text",
            "thought",
            "thought_signature",
        }:
            raise ValueError
        text += part.text
        if len(text) > 1_000_000:
            raise ValueError
    return text
