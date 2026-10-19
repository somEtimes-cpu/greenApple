"""The implemented machine cannot accidentally enter a future pipeline stage."""

import pytest

from app.evidence.state import TRANSITIONS, EvidenceTransitionError, validate_transition
from app.models import EvidenceBundleStatus as S


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (S.UPLOADED, S.QUEUED),
        (S.QUEUED, S.PREPROCESSING),
        (S.QUEUED, S.FAILED),
        (S.PREPROCESSING, S.UPLOADED),
        (S.PREPROCESSING, S.FAILED),
        (S.PREPROCESSING, S.EXTRACTING),
        (S.EXTRACTING, S.UPLOADED),
        (S.EXTRACTING, S.FAILED),
        (S.EXTRACTING, S.INTERPRETING),
        (S.INTERPRETING, S.REVIEW_REQUIRED),
        (S.INTERPRETING, S.FAILED),
        (S.REVIEW_REQUIRED, S.QUEUED),
        (S.REVIEW_REQUIRED, S.SAVED),
        (S.FAILED, S.QUEUED),
    ],
)
def test_allowed_transitions(before: S, after: S) -> None:
    validate_transition(before, after)


@pytest.mark.parametrize(
    ("before", "after"),
    [(S.UPLOADED, S.SAVED), (S.FAILED, S.UPLOADED), (S.QUEUED, S.QUEUED)]
    + [(S.PREPROCESSING, S.READY), (S.EXTRACTING, S.SAVED)],
)
def test_forbidden_transitions(before: S, after: S) -> None:
    with pytest.raises(EvidenceTransitionError):
        validate_transition(before, after)


def test_all_statuses_declared_and_future_stages_unreachable() -> None:
    assert set(TRANSITIONS) == set(S)
    future = {S.READY}
    assert not any(future & targets for targets in TRANSITIONS.values())
