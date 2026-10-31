"""Opt-in live synthetic evaluation: uv run scripts/eval_semantic.py --model ID."""

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from semantic_eval.cases import (  # noqa: E402
    CONTEXT,
    REFERENCES,
    EvalCase,
    TextEvalCase,
    load_cases,
    load_text_cases,
    passes,
)

from app.proposals.gemini import GeminiSemanticProvider  # noqa: E402
from app.proposals.semantic import (  # noqa: E402
    SemanticError,
    SemanticUnavailable,
    interpret,
)
from app.proposals.semantic_contracts import SemanticResult  # noqa: E402
from app.proposals.validation import validate_proposal  # noqa: E402


async def _interpret_with_retry(
    provider: GeminiSemanticProvider, case: EvalCase | TextEvalCase
) -> SemanticResult:
    """Retry transient provider errors (rate limits, high demand) with backoff."""
    for delay in (20, 40, 0):
        try:
            return await interpret(
                provider,
                extraction=case.extraction,
                context=CONTEXT,
                raw_user_input=case.raw_user_input
                if isinstance(case, TextEvalCase)
                else None,
            )
        except SemanticUnavailable:
            if not delay:
                raise
            await asyncio.sleep(delay)
    raise AssertionError("unreachable")


async def evaluate(model: str) -> int:
    provider = GeminiSemanticProvider(
        api_key=os.environ.get("GEMINI_API_KEY", ""), model=model
    )
    totals = [0, 0, 0]
    failed = 0
    unavailable = 0
    missing_usage = 0
    print(f"{'CASE':42} RESULT  PROMPT OUTPUT THINKING")
    cases: list[EvalCase | TextEvalCase] = [*load_cases(), *load_text_cases()]
    for case in cases:
        counts: list[int | None] = [None, None, None]
        status = "FAIL"
        try:
            result = await _interpret_with_retry(provider, case)
            counts = [
                result.usage.prompt_tokens,
                result.usage.output_tokens,
                result.usage.thinking_tokens,
            ]
            candidate = validate_proposal(
                result.proposal,
                extraction=case.extraction,
                refs=REFERENCES,
                today=CONTEXT.today,
            )
            status = "PASS" if passes(case, candidate) else "FAIL"
        except SemanticUnavailable:
            status = "UNAVAILABLE"
        except SemanticError:
            pass
        except Exception:
            # Never print provider text, raw responses or validation exceptions.
            pass
        failed += status == "FAIL"
        unavailable += status == "UNAVAILABLE"
        missing_usage += any(count is None for count in counts)
        for index, count in enumerate(counts):
            totals[index] += count or 0
        print(
            f"{case.name:42} {status:6} "
            + " ".join(str(count) if count is not None else "-" for count in counts)
        )
    print(
        f"Total known tokens: prompt={totals[0]} output={totals[1]} "
        f"thinking={totals[2]} sum={sum(totals)}"
    )
    print(
        f"Failures: {failed}; provider unavailable after retries: {unavailable}; "
        f"calls with unavailable usage fields: {missing_usage}"
    )
    return int(failed > 0 or unavailable > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    arguments = parser.parse_args()
    try:
        return asyncio.run(evaluate(arguments.model))
    except ValueError:
        print("Invalid semantic provider configuration", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
