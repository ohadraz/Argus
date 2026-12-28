"""Whether a person was paged, and how the alert came against its own rule's
wait, as the model is told both.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Final

from grounded_writing import Figure
from narration import shorter_than_the_rules_wait, the_detection_lesson_said
from postmortem_contract import DetectionLesson, FirstTold

from postmortem_writing.detection_lesson import (
    NoStartFromTheLine,
    no_start_from_the_line,
    the_detection_lesson,
)
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.figures import (
    A_MINUTE,
    AFTER_THE_WAIT_FIGURE,
    ALERTED_AFTER_THE_ONSET_FIGURE,
    DETECTION_PART_FIGURES,
    FIRST_TOLD_FIGURE,
    RULE_LOOKS_BACK_FIGURE,
    RULE_WAITS_FIGURE,
    figure_named,
    figures_of,
    the_post_beside_nobody_paged,
    what_came_after_the_wait,
)
from postmortem_writing.measuring import Measurements, PagingRule
from postmortem_writing.sources import EngagementAnswer, NotPaged


def the_paging_told(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """Whether anybody was paged, and how long the alert rule waits before it
    fires."""
    figures = figures_of(evidence, measured)

    return [
        _whether_anybody_was_paged(measured.engaged,
                                   the_post_beside_nobody_paged(evidence, measured), figures),
        *_how_long_the_rule_waits(evidence, measured, figures)
    ]


def _whether_anybody_was_paged(engaged: EngagementAnswer | NotPaged | None,
                               posted: FirstTold | None,
                               figures: Mapping[str, Figure]) -> str:
    """Whether a person was paged for the incident, and the word for each act.

    Never told it, a model fills the gap from habit - an alert pages somebody -
    and a write-up said "the alert paged" in its chain of an incident its own
    assumptions said nobody was paged for. Told the fact, it has no gap to fill;
    told that a rule fires and a person is paged, it has one word for each.

    And, where nobody was paged and Argus `posted` about the incident, that it
    did. Told only that nobody was paged, a write-up said no person was told at
    all, of an incident Argus had announced in its thread. Told to say nothing
    of who was told, the same write-up dropped that nobody was paged too - so
    the one claim is refused by name and the finding kept open beside it.
    Refused only "told", a write-up said no person was engaged, so taking part
    is refused with it. The document says the post itself, which is why the
    answer leaves it out.
    """
    if isinstance(engaged, NotPaged):
        paged = "Nobody was paged: no on-call incident was linked to this one."
    elif engaged is None:
        paged = "Whether anybody was paged could not be read."
    else:
        paged = "Somebody was paged: an on-call incident was linked to this one."

    told = ""
    if posted is not None:
        told = (f" Argus first posted about the incident in "
                f"{posted.platform} at "
                f"{figure_named(FIRST_TOLD_FIGURE, figures)}, and the document says so already: "
                f"leave that post out, and do not say that no person was told or took "
                f"part. That nobody was paged is a finding of its own.")

    return f"{paged} An alert rule fires; a person is paged.{told}"


def _how_long_the_rule_waits(evidence: IncidentEvidence,
                             measured: Measurements,
                             figures: Mapping[str, Figure]) -> list[str]:
    """How long the alert rule waits with its condition holding before it
    fires, which is part of the time from the onset to the alert - and how the
    alert came against that wait.

    Not told it, a write-up called the rule's own wait slow detection. Told it
    and not what was left of the gap after it, another counted the wait and
    called detection slow anyway. Said as a rule that fires at once where it
    waits for nothing, and as unread where nobody could read it - which is not
    the same rule. Nothing where no rule fired.

    Where no onset was measured - a disproven alarm, or one nothing dated - the
    wait as a fact of the rule and nothing of the time from the onset to the
    alert: no onset was measured to count from, and told to count the wait into
    that time, a model was pointed at a span the record does not hold.

    Where the page weighs detection, its own lesson, each span by its figure's
    name, and nothing to count beside it: counted from the onset instead, a
    write-up was handed a lag the page counts as the rule's own time. Where
    the rule's series shows no start to weigh from, that, and no lag after
    the wait: from the onset there, it is the fault's own growth.
    """
    if measured.rule_unread:
        return ["How long the alert rule waits before it fires could not be read."]

    if measured.rule is None:
        return []

    lesson = the_detection_lesson(evidence, measured)
    no_start = no_start_from_the_line(evidence, measured)

    if not measured.rule.waits:
        rule = "The alert rule fires as soon as its condition holds."
        if lesson is not None:
            return [f"{rule} {_the_lesson_said(lesson, figures)}"]

        against = (_NO_START_SAID[no_start] if no_start is not None
                   else _the_alert_against_no_wait(evidence, measured, figures))
        return [f"{rule}{against}{_the_condition_s_window(measured.rule, measured, figures)}"]

    if lesson is not None:
        return [f"The alert rule waits {figure_named(RULE_WAITS_FIGURE, figures)} with its "
                f"condition holding before it fires. {_the_lesson_said(lesson, figures)}"]

    timed = ("" if measured.onset_at is None else
             ": that wait is part of the time from the onset to the alert - count it "
             "before calling detection slow")

    against = (_NO_START_SAID[no_start] if no_start is not None
               else _the_alert_against_its_wait(evidence, measured, figures))

    return [f"The alert rule waits {figure_named(RULE_WAITS_FIGURE, figures)} with its "
            f"condition holding before it fires{timed}.{against}"
            f"{_the_condition_s_window(measured.rule, measured, figures)}"]


# What is said in place of how the alert came against its rule's wait, where
# the rule's series shows no start to weigh it from.
_NO_START_SAID: Final = {
    NoStartFromTheLine.NEVER_PAST: (
        " Its series was past its line in no minute read before the alert, so when its "
        "rule could first fire is not known."),
    NoStartFromTheLine.PAST_TOO_LATE: (
        " Its series was first read past its line less than its rule's wait before the "
        "alert, so when its rule could first fire is not known.")
}


def _the_lesson_said(lesson: DetectionLesson, figures: Mapping[str, Figure]) -> str:
    """The page's lesson on detection, as the page says it, each span shown
    by its figure's name."""
    return the_detection_lesson_said(
        lesson, lambda part, _: figure_named(DETECTION_PART_FIGURES[part], figures))


def _the_alert_against_no_wait(evidence: IncidentEvidence,
                               measured: Measurements,
                               figures: Mapping[str, Figure]) -> str:
    """How long after the onset the alert of a rule that waits for nothing
    came, as a sentence to follow the rule's own - or nothing, where no onset
    was measured to take a gap from.

    Told only that the rule fires at once, a write-up left the whole gap from
    the onset to the alert unweighed. From a minute up, by its figure; under
    one, in words, as a wait's own gap is said.
    """
    after_the_onset = what_came_after_the_wait(evidence, measured)

    if after_the_onset is None:
        return ""

    if after_the_onset < timedelta(0):
        return " The alert came before the measured onset."

    if after_the_onset < A_MINUTE:
        return (" The alert came as soon as its condition held, as near as a measured "
                "onset - a whole minute - can tell.")

    return (f" The alert came {figure_named(ALERTED_AFTER_THE_ONSET_FIGURE, figures)} after the "
            f"onset.")


def _the_condition_s_window(rule: PagingRule,
                            measured: Measurements,
                            figures: Mapping[str, Figure]) -> str:
    """How far back the rule's condition looks, as a sentence to follow the
    wait's own - or nothing, for a check that looks back over no range.

    Part of the time from the onset to the alert can be that window filling:
    "5m with no sample" holds only once five minutes have passed with none.
    Told only that it may be, a write-up was left to find how much in the
    alert's words and subtract it. Where no onset was measured - a disproven
    alarm, or one nothing dated - there was no measured onset to fill it from,
    and the look-back is said as the rule's alone.
    """
    if not rule.looks_back:
        return ""

    looks_back = f" Its condition looks back over {figure_named(RULE_LOOKS_BACK_FIGURE, figures)}"

    if measured.onset_at is None:
        return f"{looks_back}."

    return (f"{looks_back}: up to that much of the time from the onset to the alert is that "
            f"window filling - count it before calling detection slow.")


def _the_alert_against_its_wait(evidence: IncidentEvidence,
                                measured: Measurements,
                                figures: Mapping[str, Figure]) -> str:
    """How the alert came against its rule's wait, as a sentence to follow the
    wait's own - or nothing, where no onset was measured to take a gap from.

    From a minute after the wait, by its figure. Under a minute, in words: a
    measured onset is a whole minute, so seconds after the wait are inside
    what it can tell, and named they read as a lag. Sooner than the wait, as
    the page says it beside the gap - the condition held before the measured
    onset, or the series did not bear that out. Before the onset, as the page
    says that: no time from the onset is shorter than a wait when it is no
    time at all.
    """
    after_the_wait = what_came_after_the_wait(evidence, measured)

    if after_the_wait is None:
        return ""

    if measured.onset_at is not None and evidence.alerted_at < measured.onset_at:
        return " The alert came before the measured onset."

    if after_the_wait >= A_MINUTE:
        return (f" The alert came {figure_named(AFTER_THE_WAIT_FIGURE, figures)} after that "
                f"wait ended.")

    if after_the_wait >= timedelta(0):
        return (" The alert came as soon as that wait allowed, as near as a measured "
                "onset - a whole minute - can tell.")

    shorter = shorter_than_the_rules_wait(figure_named(RULE_WAITS_FIGURE, figures),
                                          held_before_the_onset=measured.rule_held_before_the_onset)

    return f" The time from the onset to the alert is {shorter}."
