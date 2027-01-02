"""What a postmortem says before any section: its title, and the rows a reader
asks about before reading any of it.

Which incident, when it was broken, how finished the document is, who wrote it
and when, when Argus first posted about it, and who ended the incident. The
two times a reader most easily takes for each other - when the service was
broken, and when this was written about it - are separate rows, each saying
which it is.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Final

from core.models import Alert
from core.stored import known
from evidence_contract import ChangeKind
from fix_contract import OpenedPullRequest
from incident_events import THE_CLAIM_WAS_NOT_IN_THE_WINDOW
from postmortem_contract import (
    ActionItemStatus,
    ImpactExtent,
    Postmortem,
    PostmortemDocument,
    TimelineMarker,
)
from pydantic import BaseModel, ConfigDict
from wording import as_a_sentence_goes_on, said_as_a_time

from postmortem_rendering.formatting import as_revision, on_the_day_and_clock
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.resolution import Escalation, ReportedResolution
from postmortem_rendering.section_keys import HeadKey
from postmortem_rendering.supporting import OPENED_AS_A_DRAFT
from postmortem_rendering.trigger import the_deploy_read_as

_THE_AUTHOR: Final = "Argus Postmortem Writer"
# A postmortem is a snapshot: each part holds as of the end of the work it
# reports, which the timeline dates - except who ended it, read afresh.
_AS_OF: Final = ("Each part is as of when the work it reports ended, which the timeline "
                 "dates; who ended the incident is as of now.")


class HeadRow(BaseModel):
    """One row above the first section: the key a destination knows it by, what the row
    is called, and what it says."""

    model_config = ConfigDict(frozen=True)

    key: HeadKey
    label: str
    line: Line


class Head(BaseModel):
    """What is said above the first section, each a line of the document, and `rows` -
    those lines as they are read.

    `first_told` is when Argus first posted about the incident where people
    could read it; `None`, and no row, where no post was accepted.

    `ended_by_whom` is whoever `ended_by` names, on its own, for a destination
    that marks the row with them; `None` where nobody is recorded.
    """

    model_config = ConfigDict(frozen=True)

    incident: Line
    date: Line
    status: Line
    written_by: Line
    first_told: Line | None = None
    ended_by: Line
    ended_by_whom: str | None

    @property
    def rows(self) -> tuple[HeadRow, ...]:
        """Each row, in the order they are read."""
        return (HeadRow(key=HeadKey.INCIDENT, label="Incident", line=self.incident),
                HeadRow(key=HeadKey.DATE, label="Date", line=self.date),
                HeadRow(key=HeadKey.STATUS, label="Status", line=self.status),
                HeadRow(key=HeadKey.WRITTEN_BY, label="Written by", line=self.written_by),
                *((HeadRow(key=HeadKey.FIRST_TOLD, label="First told", line=self.first_told),)
                  if self.first_told is not None else ()),
                HeadRow(key=HeadKey.ENDED_BY, label="Ended by", line=self.ended_by))


def a_title(postmortem: PostmortemDocument | None, alert: Alert) -> Line:
    """The document's title: the symptom in the model's words, and the change
    it began with in the record's.

    A suspected trigger stays out: the title is the one line read by everybody
    who reads nothing else, and there a change nothing tested would say the
    change did it. A document naming no symptom - one written before the model
    was asked for one, or none written at all - is titled by its alert.
    """
    if postmortem is None or not postmortem.symptom:
        return Line(runs=(Run(text=f"{alert.alert_name} on {alert.service}"),))

    # The model's words, and Markdown like the rest of them.
    symptom = Run(text=postmortem.symptom).with_code_set_apart()
    trigger = postmortem.trigger
    if trigger is None or trigger.suspected or not trigger.to_state:
        return Line(runs=symptom)

    # A deployment's subject is the service and its state a revision, so it is
    # said as the service running that revision rather than as a flag's "was" -
    # and the revision as the row of the change that deployed it says it, so
    # the document names it one way.
    if trigger.kind is ChangeKind.DEPLOY:
        read = the_deploy_read_as(trigger.to_state, postmortem)
        revision = read.short_reference if read is not None else as_revision(trigger.to_state)
        return Line(runs=(*symptom,
                          Run(text=" while "),
                          Run(text=alert.service, role=Role.CODE),
                          Run(text=" ran "),
                          Run(text=revision, role=Role.CODE)))

    return Line(runs=(*symptom,
                      Run(text=" while "),
                      Run(text=trigger.subject, role=Role.CODE),
                      Run(text=" was "),
                      Run(text=trigger.to_state)))


def a_head(postmortem: Postmortem,
           alert: Alert,
           resolution: ReportedResolution | None,
           escalation: Escalation | None = None) -> Head:
    """The rows above the first section of a written postmortem.

    `resolution` is a person's and `escalation` Argus's handing it to one, each
    read off the record when the document is shown, since a resolution can
    arrive after the document was written.
    """
    ended_by, ended_by_whom = _who_ended_it(postmortem, resolution, escalation)

    return Head(incident=Line(runs=(Run(text=alert.alert_name, role=Role.CODE),
                                    Run(text=" on "),
                                    Run(text=alert.service, role=Role.CODE))),
                date=_the_incident_s_window(postmortem),
                status=_how_finished(postmortem),
                written_by=_who_wrote_it(postmortem),
                first_told=_who_was_first_told(postmortem),
                ended_by=ended_by,
                ended_by_whom=ended_by_whom)


def the_day_it_is_dated_by(postmortem: Postmortem) -> date | None:
    """The day the head names for the incident: its onset's, where the
    timeline places one, and its alert's where it does not - as the write-up
    dates it. `None` where there is neither.

    Public because every moment below the head of that day is said by its time
    alone (`rendering`), which leans on the head having said the day."""
    began = _when_it_began(postmortem)
    if began is not None:
        return began.astimezone(UTC).date()

    detection = postmortem.detection
    return detection.alerted_at.astimezone(UTC).date() if detection is not None else None


def _when_it_began(postmortem: Postmortem) -> datetime | None:
    """Where the metrics stopped, or else where the impact began."""
    return (_the_marker(postmortem, TimelineMarker.METRICS_STOP)
            or _the_marker(postmortem, TimelineMarker.IMPACT_BEGINS))


def _the_incident_s_window(postmortem: Postmortem) -> Line:
    """From onset to back to normal, the day said once where both fall on it -
    or, where the metrics stopped at the onset, from there with them missing:
    a service nobody measured from then on may never have left normal. Where
    they resumed, from there to then, said as missing until then.

    With no onset, the alert's moment after it: every moment of that day is
    said below by its time alone, so the head is where the day is said - and
    where the metrics stopped, that too, since no marker places it there. And
    of a disproven alarm, the alert and when Argus closed it: there was no
    onset to be unknown.

    Metrics that resumed without showing the service back end the window they
    were missing for at the resume, where the impact's duration ends: said
    as still missing from the start, they would deny the minutes they came
    back for."""
    stopped = postmortem.the_metrics_stopped()
    began = _when_it_began(postmortem)
    if began is None:
        detection = postmortem.detection
        disproven = postmortem.disproven_at
        if detection is not None and disproven is not None:
            return Line(runs=(Run(text="alerted "),
                              Run.a_moment(detection.alerted_at),
                              Run(text=", disproven at "),
                              Run(text=f"{_the_end_said(detection.alerted_at, disproven)} UTC",
                                  role=Role.MOMENT, at=disproven)))

        if detection is None:
            return Line(runs=(Run(text="onset unknown"),))

        return Line(runs=(Run(text="onset unknown, alerted "),
                          Run.a_moment(detection.alerted_at),
                          *((Run(text=", metrics missing from then"),) if stopped else ())))

    impact = postmortem.impact
    ended = _the_marker(postmortem, TimelineMarker.IMPACT_ENDS)
    if ended is not None:
        window = Run(text=f"{on_the_day_and_clock(began)} to {_the_end_said(began, ended)} UTC",
                     role=Role.MOMENT, at=began, until=ended)
        # Until then only of metrics that came back then: an end a person
        # reported while they were still missing is not where they came back.
        came_back = impact is not None and impact.extent is ImpactExtent.METRICS_RESUMED
        return Line(runs=(window, Run(text=", metrics missing until then")) if came_back
                    else (window, Run(text=", metrics missing throughout")) if stopped
                    else (window,))

    if impact is not None and impact.extent is ImpactExtent.METRICS_RESUMED:
        resumed = began + impact.duration
        return Line(runs=(Run(text=f"{on_the_day_and_clock(began)} to "
                                   f"{_the_end_said(began, resumed)} UTC",
                              role=Role.MOMENT, at=began, until=resumed),
                          Run(text=", metrics missing until then, not seen back to normal")))

    since = Run.a_moment(began)
    if stopped:
        return Line(runs=(since, Run(text=", metrics missing from then")))

    if impact is None or impact.extent is not ImpactExtent.AT_LEAST:
        return Line(runs=(since, Run(text=", not seen back to normal")))

    # A lower bound is measured to the last minute read, so that is the minute
    # the service was still not back by - a finding, not a recovery missed.
    still_not = began + impact.duration
    return Line(runs=(since,
                      Run(text=", not back to normal by "),
                      Run(text=f"{_the_end_said(began, still_not)} UTC",
                          role=Role.MOMENT, at=still_not)))


def _the_end_said(began: datetime, ended: datetime) -> str:
    """The end of a window: its time alone on the day it began."""
    if ended.date() == began.date():
        return said_as_a_time(ended)

    return on_the_day_and_clock(ended)


def _how_finished(postmortem: Postmortem) -> Line:
    """Final once a person has reviewed it, and a draft until then - Google's
    convention, and the only honest word for a document nobody who could
    disagree with it has read - with how many of its items are done."""
    items = postmortem.action_items
    if items:
        done = sum(1 for item in items if item.status is ActionItemStatus.DONE)
        counted = f"{done} of {len(items)} action items are done."
    else:
        counted = "No action items."

    return Line(runs=(Run(text=f"{'Final.' if _reviewed(postmortem) else 'Draft.'} {counted}"),))


def _who_wrote_it(postmortem: Postmortem) -> Line:
    """The agent that wrote it, when, whether a person has reviewed it, and as
    of when what it says holds.

    Each part is as of the end of the work it reports, not of the writing: a
    person can resolve the incident after Argus's last move, and read as of
    the writing, what Argus held it until reads as false. Who ended it is the
    one part read off the record each time it is shown.
    """
    return Line(runs=(Run(text=f"{_THE_AUTHOR}, "),
                      Run.a_moment(postmortem.created_at),
                      Run(text=". Reviewed." if _reviewed(postmortem) else ". Not reviewed yet."),
                      Run(text=f" {_AS_OF}")))


def _who_was_first_told(postmortem: Postmortem) -> Line | None:
    """Where and when Argus first posted about the incident, as recorded - or
    nothing, where no post was accepted. Said as the post, never as who read
    it: the record shows the platform took the line, not that anybody saw it."""
    detection = postmortem.detection
    told = known(detection.first_told) if detection is not None else None
    if told is None:
        return None

    return Line(runs=(Run(text=f"{_ARGUS} posted in {told.platform}, "),
                      Run.a_moment(told.at)))


def _who_ended_it(postmortem: Postmortem,
                  resolution: ReportedResolution | None,
                  escalation: Escalation | None) -> tuple[Line, str | None]:
    """A person's resolution where there is one; else Argus closing it as
    disproven, an ending nothing moves an incident on from; else whichever
    came latest of Argus's escalation, its recommendation and the last step
    taken - a walk that acted and then gave up ended by giving up, and one
    escalated and then walked again ended by what it did then; else that
    nothing is recorded -
    with whoever that names. A refusal to act is no step taken: nothing was
    done in it, so it ended nothing, and the step that did is the last action
    before it - unless the refusal is the one that recommended what was
    refused, which hands the incident to a person as an escalation does."""
    if resolution is not None:
        runs = [Run(text=resolution.by),
                Run(text=f" from {resolution.channel}, "),
                Run.a_moment(resolution.at)]
        if resolution.note:
            runs += [Run(text=" - "), Run(text=resolution.note, role=Role.QUOTE)]

        return Line(runs=tuple(runs)), resolution.by

    if postmortem.disproven_at is not None:
        return Line(runs=(Run(text=_ARGUS),
                          Run(text=": closed it as disproven, "),
                          Run.a_moment(postmortem.disproven_at),
                          Run(text=f" - {THE_CLAIM_WAS_NOT_IN_THE_WINDOW}"))), _ARGUS

    last = next((step for step in reversed(postmortem.resolution) if step.refused is None),
                None)
    refused = next((step for step in reversed(postmortem.resolution) if step.refused is not None),
                   None)
    before = [ending.at for ending in (last, escalation) if ending is not None]
    if (postmortem.recommended_action and refused is not None
            and all(refused.at > at for at in before)):
        return _the_recommendation(postmortem.recommended_action, refused.at), _ARGUS

    if escalation is not None and (last is None or escalation.at > last.at):
        return _the_escalation(escalation, postmortem.pull_request), _ARGUS

    if last is not None:
        action = as_a_sentence_goes_on(last.action)

        return Line(runs=(Run(text=last.by),
                          Run(text=f": {action} - {last.outcome}"))), last.by

    return Line(runs=(Run(text="Not recorded."),)), None


def _the_escalation(escalation: Escalation, fix: OpenedPullRequest | None) -> Line:
    """Argus handing the incident to a person, when, and what it left them: the
    fix it proposed, where there is one, else the reason it gave."""
    runs = [Run(text=_ARGUS), Run(text=": escalated to a person, "), Run.a_moment(escalation.at)]
    if fix is not None:
        runs += [Run(text=" - "),
                 Run.a_pull_request(fix).linked_to(fix.url),
                 Run(text=f", {OPENED_AS_A_DRAFT}")]
    elif escalation.detail:
        runs += [Run(text=f" - {escalation.detail}")]

    return Line(runs=tuple(runs))


def _the_recommendation(action: str, at: datetime) -> Line:
    """Argus handing the incident to a person with the move it worked out and
    declined to make, and when."""
    return Line(runs=(Run(text=_ARGUS), Run(text=": recommended to a person, "),
                      Run.a_moment(at), Run(text=f" - {as_a_sentence_goes_on(action)}")))


# Who ends an incident by escalating it, or by recommending what to do.
_ARGUS: Final = "Argus"


def _reviewed(postmortem: Postmortem) -> bool:
    """Whether every review check has been met or failed, leaving none for a
    person - and there is a review to have met."""
    return bool(postmortem.review) and all(check.met is not None for check in postmortem.review)


def _the_marker(postmortem: Postmortem, marker: TimelineMarker) -> datetime | None:
    """When the timeline places a marker, where it places one."""
    return next((entry.at for entry in postmortem.timeline if entry.marker is marker), None)
