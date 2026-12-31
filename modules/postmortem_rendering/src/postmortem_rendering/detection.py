"""How it was found: when it began, when the alert fired, how long that took,
and how long the rule waits before it fires - where the lesson on detection
does not weigh the gap against it.

No gap where no onset was recorded: an alert time alone measures nothing.
"""

from __future__ import annotations

from datetime import timedelta

from core.models import Alert
from core.stored import known
from evidence_contract import THE_MEMORY_WENT_UNREAD
from narration import shorter_than_the_rules_wait
from postmortem_contract import Detection, PostmortemDocument
from pydantic import BaseModel, ConfigDict
from wording import as_a_sentence_opens, said_as_a_span

from postmortem_rendering.impact import the_alert_s_own_finding
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.supporting import EvidenceRow


class DetectionSection(BaseModel):
    """The sentence, or the one said in its place where detection was not
    recorded - and what the alert said, a row under the label the prose cites
    it by, `None` where its sender said nothing of its own."""

    model_config = ConfigDict(frozen=True)

    line: Line | None
    absent: str | None
    said_heading: str = "What the alert said"
    said: EvidenceRow | None = None


def the_detection(postmortem: PostmortemDocument, alert: Alert) -> DetectionSection:
    """Detection said as one sentence: the onset where there is one, then the
    alert and how long after it fired."""
    detection = postmortem.detection
    if detection is None:
        return DetectionSection(line=None, absent="How it was detected was not recorded.")

    # Where the metrics stopped, what the onset dates is their stopping, and
    # the service may have gone on serving as before - as the timeline says.
    # Read off the extent, as the head and the review read it.
    stopped = postmortem.the_metrics_stopped()
    if detection.onset_at:
        runs = [Run(text="The metrics on " if stopped else "The incident on "),
                Run(text=alert.service, role=Role.CODE),
                Run(text=" stopped at " if stopped else " began at "),
                Run.a_moment(detection.onset_at),
                Run(text=f". {alert.alert_name} fired at ")]
    elif postmortem.disproven_at is not None:
        # Not unknown: the window was read, and no minute of it departed.
        unread = (f"{as_a_sentence_opens(THE_MEMORY_WENT_UNREAD)}. "
                  if detection.memory_unread else "")
        runs = [Run(text=f"There was no onset: no minute departed from the baseline. "
                         f"{unread}{alert.alert_name} fired at ")]
    else:
        runs = [Run(text=f"The onset is unknown. {alert.alert_name} fired at ")]

    runs.append(Run.a_moment(detection.alerted_at))

    if detection.gap is not None and detection.gap >= timedelta(0):
        gap = f", {said_as_a_span(detection.gap)} later"
    elif detection.gap is not None:
        # The sender dates the alert and Argus measures the onset, and the two
        # can cross: a rule with no wait fires on the first minute that departs.
        gap = f", {said_as_a_span(-detection.gap)} before the measured onset"
    else:
        gap = ""

    if said_after := gap + _the_rules_wait(detection,
                                           weighed=postmortem.detection_lesson is not None):
        runs.append(Run(text=said_after))

    runs.append(Run(text="."))

    # An alert's own finding is the measure of the damage, and Impact says it
    # under the label it is cited by: a row here would say it again.
    said = detection.said if the_alert_s_own_finding(alert) is None else None
    return DetectionSection(line=Line(runs=tuple(runs)), absent=None,
                            said=(EvidenceRow(label=said.label,
                                              said=Line(runs=(Run(text=said.text),)))
                                  if said is not None else None))


def _the_rules_wait(detection: Detection, *, weighed: bool) -> str:
    """How long the rule's condition must hold before it fires, said beside the
    gap and never inside it - and nothing where no rule paged, or where the
    lesson on detection weighs the gap against it (`weighed`), with every other
    part the rule spends: said here as well, a page told the wait twice.

    A rule fires only once its condition has held for its wait, so an alert
    fewer minutes after the onset than that claims the condition held before
    the measured onset - said only where the series bears it out. Where a
    minute before the onset was short of the rule's line, the alert and the
    series disagree, and the page says what was read rather than which of the
    two is wrong; where nothing was read - every document written before the
    series was weighed among them - it says the alert came sooner than the
    wait and draws nothing from it. Only where the alert came after the onset;
    one dated before it says so already. A wait nobody could read is not one
    of nothing.
    """
    waits = known(detection.rule_waits)

    if known(detection.rule_wait_unread):
        return " - how long its rule waits before firing could not be read"

    if waits is None:
        return ""

    if not waits:
        return " - its rule fires as soon as its condition holds"

    if detection.gap is not None and timedelta(0) <= detection.gap < waits:
        shorter = shorter_than_the_rules_wait(said_as_a_span(waits),
                                              held_before_the_onset=detection.held_before_the_onset)
        return f" - {shorter}"

    if weighed:
        return ""

    return f" - its rule fires only once its condition has held for {said_as_a_span(waits)}"
