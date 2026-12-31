"""What a rule says to Argus in its annotations, whichever sender carries them.

A convention between whoever writes a rule and Argus, and no vendor's: the names
below and what each may hold are Argus's own, so a rule reads the same in every
alerting tool that can attach text to an alert. Read here and nowhere else - an
adapter finds the annotations in its vendor's payload and hands them over whole
(`what_the_rule_says`), and never reads one by its name.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from core.models import AlarmClaim
from pydantic import TypeAdapter, ValidationError

logger = logging.getLogger(__name__)

# The annotations an alert is read by.
#
# Every one of them is a convention two parties keep rather than a field a parser
# happens to want: a rule in the estate writes it and this module reads it. The
# claim's *values* need no constants of their own - they are `AlarmClaim`'s members,
# declared once where the field they fill is declared.
SUMMARY_ANNOTATION: Final = "summary"
ONSET_ANNOTATION: Final = "onset"
CLAIM_ANNOTATION: Final = "claim"
STALE_ENTRY_KEYS_ANNOTATION: Final = "stale_entry_keys"
STALE_ENTRIES_FOUND_ANNOTATION: Final = "stale_entries_found"

# How a list of cache keys is written into a single annotation. An annotation is
# text, so a check reporting many entries renders them as one string - and this is
# the character it renders between them.
KEYS_ARE_SEPARATED_BY: Final = ","

# What an annotation is read as. A template renders a query's value as a decimal, and
# a moment as whoever wrote the rule spells one, unix seconds among them.
_A_MOMENT: Final = TypeAdapter(datetime)
_A_COUNT: Final = TypeAdapter(int)


@dataclass(frozen=True)
class WhatTheRuleSays:
    """What one rule says of its alert, each `None` where it does not say it - and
    where what it wrote could not be read, which the log tells apart."""

    summary: str | None
    stated_onset: datetime | None
    claim: AlarmClaim
    stale_entry_keys: tuple[str, ...] | None
    stale_entries_found: int | None


def what_the_rule_says(annotations: Mapping[str, str]) -> WhatTheRuleSays:
    """What a rule says through its annotations. Every one is optional, so one that
    cannot be read is left out with a warning, and refuses nothing: an alert refused
    at this boundary is an incident nobody is told about.

    A warning names the annotation and never what it held, which is the estate's.
    """
    stale_entry_keys, stale_entries_found = _the_stale_entries_in(annotations)

    return WhatTheRuleSays(
        summary=annotations.get(SUMMARY_ANNOTATION),
        # An annotation rather than a label, because labels are an alert's
        # identity and a timestamp in one would make every firing a different
        # alert. Absent from almost every alert, and left unset rather than
        # defaulted to when the alert fired: an onset invented here would be a
        # measured minute's rival carrying none of its evidence, and would be the
        # minute somebody noticed rather than the minute it began.
        stated_onset=_the_onset_in(annotations.get(ONSET_ANNOTATION)),
        # What the rule looked at, which decides whether a window holding no
        # departure contradicts this alarm or says nothing about it.
        #
        # Read from the rule rather than worked out here, and the two things it
        # is not derived from are worth naming. Not whether an onset came with
        # it: a check can find a disagreement it cannot date, and such an alert
        # is indistinguishable from a threshold rule that stated nothing. Not the
        # rule's name either, which would be a table every rule in the estate has
        # to join and would read a rule named after its service by its spelling.
        claim=_the_claim_in(annotations.get(CLAIM_ANNOTATION)),
        stale_entry_keys=stale_entry_keys,
        stale_entries_found=stale_entries_found
    )


def _the_onset_in(stated: str | None) -> datetime | None:
    """The moment one annotation states, in UTC where it names no zone, or `None`
    where there is none or it cannot be read."""
    if stated is None:
        return None

    try:
        onset = _A_MOMENT.validate_python(stated)
    except ValidationError:
        _said_as_left_out(ONSET_ANNOTATION)
        return None

    return onset if onset.tzinfo is not None else onset.replace(tzinfo=UTC)


def _the_stale_entries_in(
    annotations: Mapping[str, str]
) -> tuple[tuple[str, ...] | None, int | None]:
    """The entries a check found stale and how many it found, each `None` where the
    rule does not say it - and both, where they do not agree.

    Annotations, for the reason the onset is one, and carried as text because an
    annotation is all there is: a check templating its finding into an alert writes
    a list, not a structure.

    A key with a comma in it splits into two addresses that look as real as the
    rest, and a template can list fewer than it found. Neither can be seen in the
    keys, and both can in the count, so keys whose count says another number, or
    cannot be read, are not used: acted on, they are some of the entries, or none.
    """
    keys = _the_keys_listed_in(annotations.get(STALE_ENTRY_KEYS_ANNOTATION))
    counted = annotations.get(STALE_ENTRIES_FOUND_ANNOTATION)

    if counted is None:
        return keys, None

    try:
        found = _A_COUNT.validate_python(counted)
    except ValidationError:
        _said_as_left_out(STALE_ENTRIES_FOUND_ANNOTATION)
        return None, None

    if keys is not None and len(keys) != found:
        logger.warning("stale entries do not agree with their count, and are left out",
                       extra={"annotation": STALE_ENTRY_KEYS_ANNOTATION,
                              "keys_listed": len(keys), "entries_found": found})
        return None, None

    return keys, found


def _said_as_left_out(annotation: str) -> None:
    logger.warning("an annotation could not be read, and is left out",
                   extra={"annotation": annotation})


def _the_claim_in(stated: str | None) -> AlarmClaim:
    """The kind of claim one annotation names, or the one a silence means.

    An absent annotation and a value no member spells answer the same way, and
    that is one judgement rather than two conveniences. Argus is not the only
    thing writing rules against this estate, so a vocabulary it does not
    recognise is an ordinary rule from somewhere else - and the series reading is
    what such a rule almost certainly is.

    Answered rather than refused for the same reason the onset is defaulted and
    not demanded: an alert rejected at this boundary is an incident nobody is
    told about, which is a worse failure than one read conservatively.
    """
    if stated is None:
        return AlarmClaim.A_SERIES_CONDITION

    try:
        return AlarmClaim(stated)
    except ValueError:
        logger.warning("unknown claim annotation", extra={"claim": stated})
        return AlarmClaim.A_SERIES_CONDITION


def _the_keys_listed_in(listed: str | None) -> tuple[str, ...] | None:
    """The keys one annotation names, or `None` where it named none.

    `None` rather than an empty tuple for an absent annotation, exactly as the
    onset is left unset: almost no alert is about a cache, and an empty tuple
    would say a check compared one against its records and found everything in
    order - a claim no ordinary alert makes and one a reader would act on.

    An annotation that is present and empty answers `None` too, and that is the
    same judgement rather than a convenience. A template that rendered nothing
    produced no keys, and the alternative is a single empty-string key, which is
    an address.
    """
    if not listed:
        return None

    return tuple(listed.split(KEYS_ARE_SEPARATED_BY))
