"""The implemented machine cannot accidentally enter a future pipeline stage."""

import pytest

from app.evidence_state import TRANSITIONS, EvidenceTransitionError, validate_transition
from app.models import EvidenceBundleStatus as S


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (S.UPLOADED, S.QUEUED),
        (S.QUEUED, S.PREPROCESSING),
        (S.QUEUED, S.FAILED),
        (S.PREPROCESSING, S.UPLOADED),
        (S.PREPROCESSING, S.FAILED),
        (S.FAILED, S.QUEUED),
    ],
)
def test_allowed_transitions(before: S, after: S) -> None:
    validate_transition(before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [(S.UPLOADED, S.SAVED), (S.FAILED, S.UPLOADED), (S.QUEUED, S.QUEUED)]
    + [(S.PREPROCESSING, stage) for stage in (S.EXTRACTING, S.READY)],
)
def test_forbidden_transitions(before: S, after: S) -> None:
    with pytest.raises(EvidenceTransitionError):
        validate_transition(before, after)


def test_all_statuses_declared_and_future_stages_unreachable() -> None:
    assert set(TRANSITIONS) == set(S)
    future = {S.EXTRACTING, S.INTERPRETING, S.REVIEW_REQUIRED, S.READY, S.SAVED}
    assert not any(future & targets for targets in TRANSITIONS.values())
