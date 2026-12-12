"""Calculate unique experience months from inclusive month ranges."""

from collections.abc import Iterable
from datetime import date


def experience_months(periods: Iterable[tuple[date, date | None]], *, as_of: date) -> int:
    def month_index(value: date) -> int:
        return value.year * 12 + value.month - 1

    cutoff = month_index(as_of)
    intervals = []
    for start, end in periods:
        first = month_index(start)
        if end is not None and month_index(end) < first:
            raise ValueError("Experience end month precedes start month")
        last = min(cutoff, month_index(end)) if end is not None else cutoff
        if first <= last:
            intervals.append((first, last + 1))

    covered = 0
    previous_end = 0
    for start, end in sorted(intervals):
        covered += max(0, end - max(previous_end, start))
        previous_end = max(end, previous_end)
    return covered
