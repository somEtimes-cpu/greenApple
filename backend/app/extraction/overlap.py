"""Conservative overlap resolution of validated per-file observations; no IO."""

from collections import Counter

from app.extraction.contracts import (
    DocumentExtraction,
    ExtractedItem,
    ExtractionOverlap,
)


def _matches(earlier: ExtractedItem, later: ExtractedItem) -> bool:
    return (
        earlier.total_amount is not None
        and earlier.total_amount == later.total_amount
        and " ".join(earlier.raw_description.casefold().split())
        == " ".join(later.raw_description.casefold().split())
        and all(
            left is None or right is None or left == right
            for left, right in (
                (earlier.quantity, later.quantity),
                (earlier.unit_price, later.unit_price),
            )
        )
    )


def _line(item: ExtractedItem) -> tuple[str, int]:
    """Where an item starts on its page: its first cited line."""
    return min((s.evidence_file_id, s.line_index) for s in item.sources)


def resolve_overlaps(
    extraction: DocumentExtraction, *, ordered_file_ids: list[str]
) -> DocumentExtraction:
    """Keep ambiguous observations; only collapse unique exact boundary runs.

    Only an item citing exactly one line that no other item cites can be merged.
    Anything else (one item printed over several lines, a shared line, lines on
    several files) is kept as observed and never treated as a duplicate.
    """
    if extraction.overlaps:
        raise ValueError("Provider must not resolve overlaps")
    pages: dict[str, list[int]] = {file_id: [] for file_id in ordered_file_ids}
    unknown: list[int] = []
    lines = Counter(
        (source.evidence_file_id, source.line_index)
        for item in extraction.items
        for source in item.sources
    )
    if any(file_id not in pages for file_id, _ in lines):
        raise ValueError("Invalid extraction observation")
    matchable: set[int] = set()
    for index, item in enumerate(extraction.items):
        files = {source.evidence_file_id for source in item.sources}
        if len(files) != 1:
            unknown.append(index)
            continue
        pages[files.pop()].append(index)
        if len(item.sources) == 1 and lines[_line(item)] == 1:
            matchable.add(index)
    for page in pages.values():
        page.sort(key=lambda index: _line(extraction.items[index])[1])

    resolved = list(extraction.items)
    representatives = list(range(len(resolved)))
    overlaps: list[ExtractionOverlap] = []
    for earlier_id, later_id in zip(ordered_file_ids, ordered_file_ids[1:]):
        earlier, later = pages[earlier_id], pages[later_id]
        matches = {
            (left, right)
            for left in earlier
            for right in later
            if {left, right} <= matchable
            and _matches(extraction.items[left], extraction.items[right])
        }
        boundary: set[tuple[int, int]] = set()
        for size in range(min(len(earlier), len(later)), 0, -1):
            candidate = set(zip(earlier[-size:], later[:size]))
            if candidate <= matches:
                boundary = candidate
                break
        left_counts = Counter(left for left, _ in matches)
        right_counts = Counter(right for _, right in matches)
        if len(boundary) == min(len(earlier), len(later)) or any(
            left_counts[left] != 1
            or right_counts[right] != 1
            or not _matches(resolved[representatives[left]], resolved[right])
            for left, right in boundary
        ):
            boundary = set()
        for left, right in sorted(boundary):
            representative = representatives[left]
            kept, duplicate = resolved[representative], resolved[right]
            resolved[representative] = kept.model_copy(
                update={
                    "sources": [*kept.sources, *duplicate.sources],
                    "confidence": max(kept.confidence, duplicate.confidence),
                    "quantity": (
                        kept.quantity
                        if kept.quantity is not None
                        else duplicate.quantity
                    ),
                    "unit_price": (
                        kept.unit_price
                        if kept.unit_price is not None
                        else duplicate.unit_price
                    ),
                }
            )
            representatives[right] = representative
        for status, pairs in (("merged", boundary), ("possible", matches - boundary)):
            if pairs:
                overlaps.append(
                    ExtractionOverlap.model_validate(
                        {
                            "earlier_file_id": earlier_id,
                            "later_file_id": later_id,
                            "earlier_line_indexes": sorted(
                                {
                                    extraction.items[i].sources[0].line_index
                                    for i, _ in pairs
                                }
                            ),
                            "later_line_indexes": sorted(
                                {
                                    extraction.items[i].sources[0].line_index
                                    for _, i in pairs
                                }
                            ),
                            "status": status,
                        }
                    )
                )
    ordered = [index for page in pages.values() for index in page] + unknown
    return extraction.model_copy(
        update={
            "items": [resolved[i] for i in ordered if representatives[i] == i],
            "overlaps": overlaps,
        }
    )
