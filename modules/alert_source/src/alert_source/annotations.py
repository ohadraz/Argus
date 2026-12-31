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
from typing import Any, Final

from core.models import AlarmClaim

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


def what_the_rule_says(annotations: Mapping[str, str]) -> dict[str, Any]:
    """The fields of an `Alert` its rule fills through its annotations, by the names
    of those fields and as written: what is a minute and what a count is the model's to
    say, and to refuse. Every one is optional, and one left out says so.
    """
    return dict(
        summary=annotations.get(SUMMARY_ANNOTATION),
        # An annotation rather than a label, because labels are an alert's
        # identity and a timestamp in one would make every firing a different
        # alert. Absent from almost every alert, and left unset rather than
        # defaulted to when the alert fired: an onset invented here would be a
        # measured minute's rival carrying none of its evidence, and would be the
        # minute somebody noticed rather than the minute it began.
        stated_onset=annotations.get(ONSET_ANNOTATION),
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
        # Annotations, for the reason the onset is one, and carried as text
        # because an annotation is all there is: a check templating its finding
        # into an alert writes a list, not a structure.
        #
        # Split on a comma, which is what such a template produces - and a key
        # holding one would split into two addresses that look exactly as real
        # as the rest. Nothing here can tell the difference, so nothing here
        # tries: the count travels beside the keys and the alert refuses itself
        # when the two disagree, which catches a bad split and a truncated list
        # with one rule.
        stale_entry_keys=_the_keys_listed_in(annotations.get(STALE_ENTRY_KEYS_ANNOTATION)),
        stale_entries_found=annotations.get(STALE_ENTRIES_FOUND_ANNOTATION)
    )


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
