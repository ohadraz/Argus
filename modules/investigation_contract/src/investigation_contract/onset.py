from __future__ import annotations

from enum import StrEnum

from core import Moment
from pydantic import BaseModel


class HowTheMinuteIsKnown(StrEnum):
    """Where the minute an investigation works from came from.

    Grades rather than measured-or-not, because the model is told a different
    thing in each and the difference is not a caveat. What it is told about a
    measured minute is a departure it can see in the rows below; about one
    measured by the rule's line, that the rows hold no calm to depart from;
    about a stated one, testimony it cannot check; about the last two, that the
    minute dates nothing at all and is only where to look from.

    Those two are apart for the rounds after: metrics that answered and dated
    nothing have said so, and metrics nobody could read may date the incident yet.
    """

    # The first minute a judged signal departed and stayed departed - derived
    # from the buckets Argus retrieved, and re-derivable by anyone reading the
    # incident.
    MEASURED = "measured"
    # Where the paging rule's own condition began to hold, in a window the
    # incident fills: measured from the same buckets, against the rule's line,
    # since the window has too little calm for a baseline to be drawn from.
    MEASURED_BY_THE_RULES_LINE = "measured-by-the-rules-line"
    # Testimony from whatever raised the alert, for a window in which nothing
    # departs. Checkable against nothing Argus holds, which is exactly why the
    # model is told which of the two it has.
    STATED_BY_THE_ALERT = "stated-by-the-alert"
    # Neither. Nothing in the window departs - or the metrics answered with no
    # minute in them - the alert dated nothing, and what stands in for an onset
    # is the minute the alarm itself fired in. Reached by an alert reporting a
    # finding no series carries, by a rule whose own series the window lacks, and
    # by a window with no minutes in it; a flat window under a rule watching a
    # series it carries is a disproof rather than an incident with no date.
    NOTHING_DATES_IT = "nothing-dates-it"
    # Neither, and no read of the metrics was answered: the alarm's own minute
    # again, until a round whose read is answered finds one that is no later.
    THE_METRICS_WENT_UNREAD = "the-metrics-went-unread"

    @property
    def is_from_the_metrics(self) -> bool:
        """Whether the metrics dated the minute, by whichever measure - and so
        whether a level moved in the incident, for a recovery to bring back."""
        return self in (HowTheMinuteIsKnown.MEASURED,
                        HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE)

    @property
    def dates_nothing(self) -> bool:
        """Whether the minute is the alarm's own, which is where to look from and
        not when anything began."""
        return self in (HowTheMinuteIsKnown.NOTHING_DATES_IT,
                        HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD)


class EstablishedOnset(BaseModel, frozen=True):
    """The minute an incident is dated from, and how that minute is known.

    One value rather than two fields beside each other, because the grade is a
    fact about this minute and no other: carried apart, a later round could keep
    the one and re-derive the other from a window Argus has since acted on, and
    grade a stated minute by a departure the action left behind.

    Established once, by the first round that had a minute at all. An incident
    has one beginning, and a later round reads a window Argus has already acted
    on - a departure found there is what followed the action, not a better
    reading of when the incident began. The one exception is a minute that stands
    in for metrics nobody could read: a later round may measure one no later than
    it, and nothing Argus did came before the alarm.

    A contract rather than the Investigator's own type, because the walk carries
    it from one round to the next and dates the incident's end against it.
    """

    minute: Moment
    how_known: HowTheMinuteIsKnown
