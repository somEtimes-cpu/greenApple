"""Raw request documentation without FastAPI's pre-authorization body parsing."""

from typing import Any


def request_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline definitions because raw OpenAPI extras do not relocate references."""
    definitions = schema.get("$defs", {})

    def inline(value: Any) -> Any:
        if isinstance(value, list):
            return [inline(item) for item in value]
        if isinstance(value, dict):
            if "$ref" in value and value["$ref"].startswith("#/$defs/"):
                return inline(definitions[value["$ref"].removeprefix("#/$defs/")])
            return {
                key: inline(item)
                for key, item in value.items()
                if key not in {"$defs", "discriminator"}
            }
        return value

    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": inline(schema)}},
        }
    }
