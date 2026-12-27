"""BambooHR's published pay grades and bands, as BambooHR writes them.

Every field BambooHR publishes for the document is here, those Argus reads and
those it does not, so that a consumer coming to read one finds it as BambooHR
says it. Two of them are easy to get wrong:
- `min`, `mid` and `max` are plain numbers, and `percentageRange` is an object
  holding its value beside its own errors and warnings - its value null for a
  band stated by its three figures, which is every band here.
- The figures, the currency and the names may be null, and `compensationType`
  may not: a level nobody filled in is published with what it lacks said as null.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any, Final

# What a level's figures are paid by.
SALARY: Final = "Salary"
HOURLY: Final = "Hourly"


@dataclass(frozen=True)
class Level:
    """One compensation level: what it pays, by what, and the titles on it.

    Any figure, and the currency, may be `None`: nobody has entered it.
    """

    minimum: float | None
    midpoint: float | None
    maximum: float | None
    currency_code: str | None
    job_titles: tuple[str, ...]
    compensation_type: str = SALARY


def a_document_as_bamboohr_writes(*groups: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The whole document: each of `groups` a group of levels already written,
    groups and levels alike numbered and named by their place in it."""
    numbers = count(start=1)

    return {
        "groups": [
            {
                "groupId": group,
                "groupName": f"Group {group}",
                "levels": [{"levelId": number, "levelName": f"Level {number}", **level}
                           for level, number in zip(levels, numbers, strict=False)]
            }
            for group, levels in enumerate(groups, start=1)
        ]
    }


def a_level_as_bamboohr_writes(level: Level) -> dict[str, Any]:
    """One level, but for the number and name its place in the document gives it.
    The titles on it are numbered in the order they are held."""
    return {
        "min": level.minimum,
        "mid": level.midpoint,
        "max": level.maximum,
        "currencyCode": level.currency_code,
        "percentageRange": {"value": None, "errors": [], "warnings": []},
        "compensationType": level.compensation_type,
        "jobTitles": [
            {"id": number, "jobTitle": title}
            for number, title in enumerate(level.job_titles, start=1)
        ]
    }
