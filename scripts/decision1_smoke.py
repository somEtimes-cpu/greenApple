"""Explicit live opt-in; one synthetic receipt, no dotenv or private fixtures."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.decision_shadow.client import (  # noqa: E402
    DecisionClient,
    DecisionSettings,
    DecisionState,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--live", action="store_true", help="allow one external synthetic request"
    )
    args = parser.parse_args()
    if not args.live:
        parser.error("--live is required; no request made")
    try:
        settings = DecisionSettings.from_environment()
        if settings is None:
            raise ValueError
        result = asyncio.run(
            DecisionClient(settings).decide(
                state=DecisionState(
                    merchant="Synthetic Grocery", items="apples, bread, milk"
                ),
                criteria={
                    "c0": "Food: prepared meals",
                    "c1": "Grocery: groceries",
                    "c2": "Utilities: household utilities",
                },
            )
        )
    except Exception:
        raise SystemExit("Decision-1 smoke failed") from None
    answer = result.answers.category
    print(
        f"ok choice={answer.choice} probability={answer.probabilities[answer.choice]} "
        f"confidence={answer.confidence} input_tokens={result.usage.input_tokens} "
        f"cost={result.usage.cost}"
    )


if __name__ == "__main__":
    main()
