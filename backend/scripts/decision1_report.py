"""Operator report: uv run scripts/decision1_report.py --ledger UUID."""

import argparse
from uuid import UUID

from app.decision_shadow.report import decision_report
from app.provisioning.settings import ProvisioningSettings, make_engine


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=UUID, required=True)
    args = parser.parse_args()
    try:
        engine = make_engine(ProvisioningSettings.from_environment())
        try:
            report = decision_report(engine=engine, ledger_id=args.ledger)
        finally:
            engine.dispose()
    except Exception:
        raise SystemExit("Decision-1 report unavailable") from None
    print(report.render())


if __name__ == "__main__":
    main()
