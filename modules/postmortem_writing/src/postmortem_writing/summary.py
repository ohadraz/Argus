"""The executive summary, written by code.

Asked to write it, write-ups left out how long the incident ran, told the reader
what the brief told the model, and said a draft fix "corrects" what nothing ran.
Everything in it but the cause is a fact the record holds - when it broke and
for how long, how bad it got, what customers lost, what Argus did and what it
left to a person - so it is said here, in the words the rest of the document
says it in, every figure as the page writes it (`figures`). The model gives
only what code cannot: the cause in plain words, and what is still at risk.

The order is the one a reader asks in: when and for how long, how bad, why,
what was done, and what is left.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Final

from mitigation_contract import whether_it_can_be_put_back
from narration import what_narrowed_reads_leave_out
from postmortem_contract import ImpactExtent, ResolutionStep

from postmortem_writing.estimate import LatencyLevels
from postmortem_writing.evidence import ActionRecord, IncidentEvidence
from postmortem_writing.extent import the_extent
from postmortem_writing.figures import (
    ACTED_FIGURE,
    ALERT_RAISED_FIGURE,
    ARGUS_STOPPED_FIGURE,
    BACK_TO_NORMAL_FIGURE,
    BEGAN_FIGURE,
    CUSTOMER_LOSS_FIGURE,
    DURATION_FIGURE,
    ERRORS_AT_WORST_FIGURE,
    ERRORS_BEFORE_FIGURE,
    ERRORS_WHILE_BROKEN_FIGURE,
    LATENCY_AT_WORST,
    LATENCY_BEFORE,
    LOG_READING_ENDED_FIGURE,
    LOGS_REACH_UNTIL_FIGURE,
    METRICS_RESUMED_AT_FIGURE,
    METRICS_STOPPED_AT_FIGURE,
    QUANTILE_SAID,
    SERIES_AT_WORST_FIGURE,
    SERIES_BEFORE_FIGURE,
    figures_of,
    latency_figure,
    the_day_said_off_the_page,
    the_latency_told,
    with_every_day_said,
)
from postmortem_writing.labels import (
    ACTION_ITEM_PREFIX,
    ACTION_PREFIX,
    CANDIDATE_PREFIX,
    label_of,
)
from postmortem_writing.measuring import Measurements
from postmortem_writing.sections import (
    SEE_WHETHER_SYNC_IS_OFF,
    SYNC_GOES_BACK_ON,
    TURN_SYNC_BACK_ON,
    WRITE_THE_FIX_AGAIN,
    causes_of,
    inside_a_sentence,
    record_action_items_of,
    resolution_of,
    the_unproposed_fix_item,
    whose_sync_may_be_off,
    whose_sync_was_left_off,
)

type _Written = Callable[[str], str]

# A place in a count as a sentence says it, as far as an investigation forms
# candidates.
_PLACES: Final = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh",
                  "eighth", "ninth", "tenth")
# Past the tenth, the ending a place in figures takes by its last digit, and
# the teens that take "th" whatever they end in.
_ENDINGS: Final = {1: "st", 2: "nd", 3: "rd"}
_TAKING_TH_WHATEVER_THEY_END_IN: Final = range(11, 14)

# A candidate's label as the summary writes it after the candidate's place, and
# an action item's after what it is about.
_A_ROW_S_LABEL: Final = re.compile(rf" \((?:{CANDIDATE_PREFIX}\d+|{ACTION_ITEM_PREFIX}\d+)\)")
# An action item named as what is left to do - "writing it again is AI-3" - and
# what it says where there is no such row: every item the summary names so is
# open, and nobody's.
_IS_AN_ITEM: Final = re.compile(rf" is {ACTION_ITEM_PREFIX}\d+")
_IS_LEFT_TO_A_PERSON: Final = " is left to a person"


def the_executive_summary(evidence: IncidentEvidence,
                          measured: Measurements,
                          cause: str | None,
                          still_at_risk: str | None) -> str:
    """The summary in one paragraph: the record's facts around the model's two
    sentences, either left out where the model gave none.

    Every instant with its day where Argus stopped on another day than the one
    the incident began: the paragraph is posted where no head dates the
    incident, and there a bare time reads as the day it is read."""
    figures = figures_of(evidence, measured)
    if (day := the_day_said_off_the_page(evidence, measured)) is not None:
        figures = with_every_day_said(figures, day)

    def written(name: str) -> str:
        return figures[name].written

    def written_if_any(name: str) -> str | None:
        return figures[name].written if name in figures else None

    # No stretch, no harm and no loss to say of an alarm there was nothing
    # behind: said as one, it read as a service broken from the alert and
    # never back. The model's cause sentence says why it was disproven, and
    # whatever Argus did before it found so is still said.
    if evidence.disproven:
        return " ".join([
            f"The alert came at {written(ALERT_RAISED_FIGURE)}, and Argus closed it as "
            f"disproven at {written(ARGUS_STOPPED_FIGURE)}.",
            *([cause] if cause else []),
            *_what_argus_did(evidence, measured, written),
            *_what_it_left_to_a_person(evidence, measured),
            *([still_at_risk] if still_at_risk else [])
        ])

    return " ".join([
        *_when_and_for_how_long(measured,
                                read=(bool(evidence.log_lines)
                                      or evidence.log_reading_ended is not None
                                      or bool(evidence.logs_narrowed_to)),
                                narrowed_to=evidence.logs_narrowed_to,
                                written=written,
                                written_if_any=written_if_any),
        *_how_bad(measured, the_latency_told(evidence, measured), written),
        _what_customers_lost(measured, written),
        *([cause] if cause else []),
        *_what_argus_did(evidence, measured, written),
        *_what_it_left_to_a_person(evidence, measured),
        *([still_at_risk] if still_at_risk else [])
    ])


def said_off_the_page(summary: str) -> str:
    """The summary as said where the document's rows are not: without the
    label after each candidate's place or an action item's subject, which leads
    to its row on the page and to nothing anywhere else. What comes before it
    still says which it was. Where an item's label is what the sentence ends on,
    it says what the item is instead: left to a person."""
    return _IS_AN_ITEM.sub(_IS_LEFT_TO_A_PERSON, _A_ROW_S_LABEL.sub("", summary))


def _when_and_for_how_long(measured: Measurements,
                           *,
                           read: bool,
                           narrowed_to: Sequence[str],
                           written: _Written,
                           written_if_any: Callable[[str], str | None]) -> list[str]:
    """When it broke and for how long, on the four stretches the brief tells
    apart: back to normal, ended by a person's report, never seen back, and
    unseen because the metrics stopped - this last with how far the service's
    own logs reach into it and where their reading ended, said apart, since
    where the lines stop is as often where the reading did. Where the metrics
    resumed, the stretch ends there, and where the rows they resumed with did
    not show the service back to normal, that is said too.

    An end a person reported is said as their report, never as back to normal:
    that is what the metrics showing it means everywhere else, and the metrics
    showed nothing of this end.

    With no onset measured, said so, and the time counted from the alert
    rather than from when it broke: the alert is when the rule fired.

    A stretch never seen back ends at the incident's ending, said as the
    instant it was still not back by rather than as when Argus stopped
    working on it: a walk ending in a recommendation or a mitigation goes on
    to Code-Fix after it.
    """
    onset = measured.onset_at is not None
    said = [] if onset else [f"No onset was measured; the alert came at {written(BEGAN_FIGURE)}."]
    later = "later" if onset else "after the alert"
    broke = f"The service broke at {written(BEGAN_FIGURE)} and was" if onset else "The service was"

    # Never disproven here: a disproven alarm's summary says no stretch at all.
    match the_extent(measured, disproven=False):
        case ImpactExtent.METRICS_RESUMED:
            showed = ("" if measured.back_to_normal_at is not None
                      else ", not showing it back to normal")
            return [*said,
                    f"No metrics were collected from {written(METRICS_STOPPED_AT_FIGURE)} until "
                    f"they resumed at {written(METRICS_RESUMED_AT_FIGURE)}, "
                    f"{written(DURATION_FIGURE)} later{showed}.",
                    _what_the_logs_show(read=read, narrowed_to=narrowed_to,
                                        written_if_any=written_if_any)]
        # A person's report while they were still missing ended the stretch,
        # and the duration runs to it, not to the close.
        case ImpactExtent.METRICS_MISSING if measured.reported_by is not None:
            return [*said,
                    f"No metrics were collected from {written(METRICS_STOPPED_AT_FIGURE)} on, and "
                    f"they had not resumed when {measured.reported_by} reported the incident "
                    f"resolved at {written(BACK_TO_NORMAL_FIGURE)}, "
                    f"{written(DURATION_FIGURE)} later.",
                    _what_the_logs_show(read=read, narrowed_to=narrowed_to,
                                        written_if_any=written_if_any)]
        case ImpactExtent.METRICS_MISSING:
            return [*said,
                    f"No metrics were collected from {written(METRICS_STOPPED_AT_FIGURE)} on, and "
                    f"they had not resumed by {written(ARGUS_STOPPED_FIGURE)}, "
                    f"{written(DURATION_FIGURE)} later.",
                    _what_the_logs_show(read=read, narrowed_to=narrowed_to,
                                        written_if_any=written_if_any)]
        case ImpactExtent.REPORTED:
            return [*said,
                    *([f"The service broke at {written(BEGAN_FIGURE)}."] if onset else []),
                    f"{measured.reported_by} reported the incident resolved at "
                    f"{written(BACK_TO_NORMAL_FIGURE)}, {written(DURATION_FIGURE)} {later}."]
        case ImpactExtent.AT_LEAST:
            return [*said,
                    f"{broke} not back to normal by {written(ARGUS_STOPPED_FIGURE)}, "
                    f"at least {written(DURATION_FIGURE)} {later}."]
        # DISPROVEN beside it only to close the match: asked with
        # `disproven=False`, the rule never answers it.
        case ImpactExtent.MEASURED | ImpactExtent.DISPROVEN:
            return [*said,
                    f"{broke} back to normal at {written(BACK_TO_NORMAL_FIGURE)}, "
                    f"{written(DURATION_FIGURE)} {later}."]


def _what_the_logs_show(*,
                        read: bool,
                        narrowed_to: Sequence[str],
                        written_if_any: Callable[[str], str | None]) -> str:
    """How far the service's own logs reach into the stretch the metrics did
    not cover, and where their reading ended - said apart, since where the
    lines stop is as often where the reading did. And said where they show
    nothing: a summary silent on the logs reads the same as one whose logs
    nobody looked at. A read that came back empty is a read: the service gone
    quiet in its logs too is not nobody having looked.

    Once where the two are the same instant as written: said twice, one
    instant reads as two facts.

    Where any read was narrowed to `narrowed_to`, the reading said is the
    whole reads', and what the narrowed ones cannot say follows: a line they
    did not return may still have been logged."""
    if not read:
        return "No logs were read."

    reach = written_if_any(LOGS_REACH_UNTIL_FIGURE)
    ended = written_if_any(LOG_READING_ENDED_FIGURE)
    whole = " whole" if narrowed_to else ""
    narrowed = f" {what_narrowed_reads_leave_out(narrowed_to)}" if narrowed_to else ""
    if reach is None:
        logs, they = "No log line read reaches into that stretch", "the logs"
    else:
        logs, they = f"The service's own logs reach into that stretch until {reach}", "they"

    if ended is None:
        return f"{logs}.{narrowed}"

    if ended == reach:
        return f"{logs}, as far as they were read{whole}.{narrowed}"

    return f"{logs}, and {they} were read{whole} up to {ended}.{narrowed}"


def _how_bad(measured: Measurements,
             latency_told: list[LatencyLevels],
             written: _Written) -> list[str]:
    """Failed requests where they rose beyond what the service reaches alone,
    how much longer requests took where the brief tells it, and the series its
    alert watches where that got worse - each on its own, since the series is
    harm whatever the failed requests did: a fault in what the service answers
    fails no request, and a latency incident with a small rise in failures is
    not summed up by them.

    The latency before the series: what the people using the service felt,
    then what paged. Given only the series, a summary of a service whose
    requests took about six and a half times as long at worst gave the memory
    its alert watched as the harm, which nobody using the service felt.

    Except where the series is the error rate itself: then it is the failed
    requests, said already where they rose, and only how bad its worst minute
    got is new - and where no rise was measured, its going from one level to
    another is no harm, and said as what the alert watches it reads as one."""
    said = []

    rates = measured.error_rates
    rose = rates is not None and rates.a_rise_was_measured
    if rose:
        said.append(f"{written(ERRORS_WHILE_BROKEN_FIGURE)} of requests failed while it was "
                    f"broken, against {written(ERRORS_BEFORE_FIGURE)} before it began.")

    if latency_told:
        said.append(_how_much_longer_requests_took(latency_told, written))

    levels = measured.rule_series
    if (levels is not None and levels.got_worse and rates is not None
            and measured.rule_watches.is_the_error_rate):
        if rose:
            said.append(f"At its worst, {written(ERRORS_AT_WORST_FIGURE)} failed.")
    elif levels is not None and levels.got_worse:
        said.append(f"What its alert watches went from {written(SERIES_BEFORE_FIGURE)} before "
                    f"it began to {written(SERIES_AT_WORST_FIGURE)} at its worst.")

    return said


def _how_much_longer_requests_took(latency_told: list[LatencyLevels],
                                   written: _Written) -> str:
    """Each quantile the brief tells, from before it began to its worst - as
    the series is said beside it - and named as the brief names it, the first
    with the verb and the rest after it."""
    def before(latency: LatencyLevels) -> str:
        return written(latency_figure(latency.quantile, LATENCY_BEFORE))

    def worst(latency: LatencyLevels) -> str:
        return written(latency_figure(latency.quantile, LATENCY_AT_WORST))

    first, *rest = latency_told
    clauses = [f"{QUANTILE_SAID[first.quantile]} went from {before(first)} before it began "
               f"to {worst(first)} at its worst",
               *(f"{QUANTILE_SAID[latency.quantile]} from {before(latency)} to {worst(latency)}"
                 for latency in rest)]

    joined = (clauses[0] if len(clauses) == 1
              else f"{', '.join(clauses[:-1])}, and {clauses[-1]}")

    return f"Requests took longer: {joined}."


def _what_customers_lost(measured: Measurements, written: _Written) -> str:
    """The loss in the brief's words - how far the shop's takings fell short
    beyond how much those hours vary, a floor so far where the service was not
    seen back - or why none was estimated, by its own reason. A loss of
    nothing as the brief says it too: "took no less" reads as at least as
    much, where the shop may have taken less within the variation."""
    if measured.loss is None:
        why = ("no onset was measured to count it from" if measured.onset_at is None
               else "the shop's takings could not be read")
        return f"No loss was estimated: {why}."

    unended = measured.back_to_normal_at is None
    fell_short = (f"{'So far, the' if unended else 'The'} shop's takings fell short of the "
                  f"same hours on earlier weeks by")

    if not measured.loss:
        return f"{fell_short} no more than those hours vary on their own, if at all."

    return (f"{fell_short} {'at least ' if unended else ''}{written(CUSTOMER_LOSS_FIGURE)}, "
            f"beyond how much those hours vary on their own.")


def _what_argus_did(evidence: IncidentEvidence,
                    measured: Measurements,
                    written: _Written) -> list[str]:
    """Each action with what it came to, in the resolution's words; each one an
    earlier incident like this one had already tried, with what it came to
    there; and where the service was back before the action credited with it,
    that it was, so the action is not read as what brought it back.

    Not one never performed and known to have changed nothing: there is
    nothing Argus did to say, and where a tier said why, its cause is said
    untested with that why a sentence later (`_what_it_left_to_a_person`) -
    listed here too, the one attempt was said twice. One never performed that
    left something on the way, or may have, is said: that change still
    stands."""
    to_say = {label_of(ACTION_PREFIX, position)
              for position, action in enumerate(evidence.actions, start=1)
              if not _changed_nothing(action)}
    taken = [_an_action_taken(step)
             for step in resolution_of(evidence) if step.label in to_say]
    said = [f"What Argus did: {'; '.join(taken)}."] if taken else []
    said.extend(_what_it_came_to_before(action)
                for action in evidence.actions
                if action.tried_before and action.progress.its_change_was_made() is True)

    credited = evidence.credited_action
    if measured.back_before_the_action and credited is not None:
        said.append(f"The service was back to normal at {written(BACK_TO_NORMAL_FIGURE)}, "
                    f"before Argus {inside_a_sentence(credited.action)} at "
                    f"{written(ACTED_FIGURE)} - so not because of it.")

    return said


def _changed_nothing(action: ActionRecord) -> bool:
    """Whether an action is known to have changed nothing: never performed,
    nothing of it to put back, and what it left known. For one never
    performed, something to put back is something it left on the way."""
    return (action.progress.its_change_was_made() is False
            and not action.has_a_way_back
            and action.left_behind_known)


def _an_action_taken(step: ResolutionStep) -> str:
    """An action and what it came to, with whether it can be put back only
    where it can: one with no way back comes to "nothing to put back", and the
    same words beside it said it twice in one clause."""
    way_back = (f" ({whether_it_can_be_put_back(has_a_way_back=step.has_a_way_back,
                                                left_behind_known=step.left_behind_known)})"
                if step.has_a_way_back else "")
    return f"{inside_a_sentence(step.action)}{way_back} - {step.outcome}"


def _what_it_came_to_before(action: ActionRecord) -> str:
    """That an earlier incident like this one had already taken this action,
    and what it came to there - on every one that had, where it came to the
    same, and how often each where it did not.

    Said where a reader looks first because nothing else there says it: told
    only what this incident did, a revert reads as a fresh experiment where it
    repeated one that had already failed. Only of an action performed, whose
    words say what was done: one never performed is said as not done."""
    verdicts = Counter(action.tried_before)
    taken = inside_a_sentence(action.action)

    if len(action.tried_before) == 1:
        return (f"On an earlier incident like this one, Argus had also {taken}, and it "
                f"was {action.tried_before[0]} there.")

    if len(verdicts) == 1:
        return (f"On {len(action.tried_before)} earlier incidents like this one, Argus had "
                f"also {taken}, and it was {action.tried_before[0]} on each.")

    came_to = " and ".join(f"{verdict} on {count}" for verdict, count in verdicts.items())
    return (f"On {len(action.tried_before)} earlier incidents like this one, Argus had also "
            f"{taken}: it was {came_to}.")


def _what_it_left_to_a_person(evidence: IncidentEvidence,
                              measured: Measurements) -> list[str]:
    """That Argus handed the incident to a person, where it ran out of moves;
    each cause Argus held back from testing, with why in its own words - not
    its row's "never tried: ...", which would say it twice - the draft fix, or
    the fix written and not kept with the record's item that writes it again,
    automatic sync an action left off, and the action recommended and not
    taken. Never as having fixed anything: nothing ran the fix, and nothing
    took the recommendation.

    Sync left off with when it goes back on, and the record's item that turns
    it back on: what turning it on sooner does the item says, where whoever
    turns it on reads it - said here as well, the page carried the sentence
    twice, word for word. The when stays, because off the page the item's label
    goes and a channel reading only that it was left off is told neither. Once
    for each application, after the fix, as the action items take it. And where
    nobody can say whether an action left it off, that, with when it goes back on
    too, and the item that sends somebody to look.

    A cause by its place, not its summary: that is the investigator's own
    sentences, and set inside this one they run on into the reason. Its place
    among the candidates formed, as its label counts it - candidates blaming
    one move are one row, and the label still counts each - and not its rank,
    which restarts with each round; and its label after it, which leads to
    its row on the page and to nothing where the summary is said on its own."""
    held_back = [f"Argus did not test the "
                 f"{_counted(int(cause.label.removeprefix(CANDIDATE_PREFIX)))} candidate it "
                 f"formed ({cause.label}): "
                 f"{cause.decided.result.rstrip('.')}."
                 for cause in causes_of(evidence.candidates)
                 if not cause.decided.tested and cause.decided.result]
    pull_request = evidence.pull_request
    recommended = evidence.recommended_action
    numbered = {item.text: item.number
                for item in record_action_items_of(evidence, measured.back_to_normal_at)}

    return [*(["Argus handed the incident to a person."] if evidence.escalated else []),
            *held_back,
            *([f"Argus opened a draft fix, {pull_request.name}, for a person to review and "
               f"merge.{_what_merging_it_alone_does(evidence)}"]
              if pull_request is not None else []),
            *([f"Code-Fix kept none of the fix it wrote, which helps only once code outside "
               f"the repository changes as well: writing it again is "
               f"{numbered[WRITE_THE_FIX_AGAIN]}."]
              if evidence.fix_needs_code_outside else []),
            *_the_fix_left_unproposed(evidence, numbered),
            *(f"Argus left automatic sync of {application} off, to be turned back on "
              f"{SYNC_GOES_BACK_ON} "
              f"({numbered[TURN_SYNC_BACK_ON.format(application=application)]})."
              for application in whose_sync_was_left_off(evidence)),
            *(f"Argus may have left automatic sync of {application} off, and nobody can say: "
              f"somebody has to look, and turn it back on {SYNC_GOES_BACK_ON} "
              f"({numbered[SEE_WHETHER_SYNC_IS_OFF.format(application=application)]})."
              for application in whose_sync_may_be_off(evidence)),
            *([f"Argus recommends this and did not take it: "
               f"{inside_a_sentence(recommended).rstrip('.')}."]
              if recommended else [])]


def _the_fix_left_unproposed(evidence: IncidentEvidence, numbered: dict[str, str]) -> list[str]:
    """A fix Code-Fix wrote and could propose nowhere, with the record's item
    that proposes it - or nothing where no such fix was written."""
    item = the_unproposed_fix_item(evidence)

    if item is None:
        return []

    if evidence.fix_branch_written is None:
        return [f"Code-Fix could not put the fix it wrote on a branch: writing it again is "
                f"{numbered[item]}."]

    return [f"Code-Fix could not propose the fix it wrote: opening its pull request from "
            f"{evidence.fix_branch_written} is {numbered[item]}."]


def _what_merging_it_alone_does(evidence: IncidentEvidence) -> str:
    """That the draft fix changes what runs only once a deploy carries it,
    where the branch it was written against does not contain the revision that
    ran - or nothing, where it does or nobody established it.

    Said by the document rather than asked of the model: told it in the brief,
    write-ups said it in fifteen of fifteen and then in two of five, the rest
    dropping it, and with it that merging alone changes nothing that runs.
    """
    if evidence.fix_holds_what_ran is not False or evidence.fix_branch_read is None:
        return ""

    return (f" It was written against {evidence.fix_branch_read}, which does not contain "
            f"the revision that ran: merged, it changes what runs only once a deploy "
            f"carries it.")


def _counted(place: int) -> str:
    """A place counted from one, as a sentence says it: in words to the tenth,
    and past it in figures with the ending English gives each - the teens
    taking "th" whatever they end in."""
    if place <= len(_PLACES):
        return _PLACES[place - 1]

    if place % 100 in _TAKING_TH_WHATEVER_THEY_END_IN:
        return f"{place}th"

    return f"{place}{_ENDINGS.get(place % 10, 'th')}"
