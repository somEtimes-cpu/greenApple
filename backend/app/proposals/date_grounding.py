"""Ground receipt dates in their source components, without inventing facts."""

import re
from collections import Counter
from datetime import date, timedelta

_MONTHS = (
    "january february march april may june july august "
    "september october november december"
).split()


def _grounded_date(raw: str | None, suggested: date | None, today: date) -> date | None:
    if not raw:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        try:
            suggested = date.fromisoformat(raw)
        except ValueError:
            return None
    if suggested is None or not date(2000, 1, 1) <= suggested <= today + timedelta(
        days=1
    ):
        return None
    # Clock values cannot fill missing date components; each token is used once.
    date_text = re.sub(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)", "", raw)
    numbers = re.findall(r"\d+", date_text)
    year = (
        str(suggested.year)
        if any(len(token) == 4 for token in numbers)
        else f"{suggested.year % 100:02d}"
    )
    if year not in numbers:
        return None
    numbers.remove(year)
    words = set(re.findall(r"[a-z]+", raw.lower()))
    month = _MONTHS[suggested.month - 1]
    month_names = {month, month[:3]} | ({"sept"} if suggested.month == 9 else set())
    required = Counter([suggested.day])
    if not month_names & words:
        required[suggested.month] += 1
    available = Counter(int(token) for token in numbers if len(token) <= 2)
    if required <= available:
        return suggested
    return None
