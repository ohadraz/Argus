"""The sections of the document that code writes, from the record and what was
measured of it.

Impact, detection, trigger, resolution and the hypotheses considered are each a
fact the incident left behind, arranged for a reader - never a question for the
model. A model asked when the alert fired, or which change caused it, would be
answering something the record already holds, and an answer that disagreed
would be indistinguishable from one that agreed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from anomaly import the_end_of_the_onset
from change_attribution import (
    the_change_it_is,
    the_changes_named,
    the_deploys_that_carried,
    the_file_and_key,
    the_first_of_each_run,
)
from core.stored import written_now
from evidence_contract import (
    FLAG_KINDS,
    ChangeEvent,
    ChangeKind,
    DeploymentComparison,
    FileRead,
    ServiceDependency,
    flag_state_name,
)
from fix_contract import OpenedPullRequest
from investigation_contract import ChannelReading
from mitigation_contract import ActionProgress, Verdict
from narration import (
    A_PERSON,
    ARGUS,
    THE_PARTS_OF_ARGUS,
    as_a_clause,
    said_as_a_state,
    said_as_the_document_shows,
)
from postmortem_contract import (
    CANDIDATE_PREFIX,
    NOT_JUDGED,
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    CandidateConsidered,
    CitedEvidence,
    Detection,
    ErrorRateLevels,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    LatencyHarm,
    LogsInTheGap,
    NoTrigger,
    NoVerdict,
    ResolutionStep,
    RuleSeriesBeforeTheAlert,
    RuleSeriesHarm,
    TimelineEntry,
    TimelineMarker,
    Trigger,
    WhatBecame,
    WhyNoTrigger,
)

from postmortem_writing.estimate import LatencyLevels, Unmeasured
from postmortem_writing.evidence import CandidateRecord, IncidentEvidence
from postmortem_writing.extent import the_extent
from postmortem_writing.labels import (
    ACTION_PREFIX,
    ALERT_PREFIX,
    NARRATION_PREFIX,
    OUTSIDE_THE_WALK_PREFIX,
    PRODUCTION_CHANGE_PREFIX,
    action_item_number,
    label_of,
)
from postmortem_writing.log_groups import labels_reaching_into
from postmortem_writing.log_reach import the_last_minute_logged_inside
from postmortem_writing.measuring import Measurements

# What a refusal to act came to, in the resolution's outcome column - and an
# action a person's ending stopped before it was done.
NOT_TAKEN: Final = "not taken"

# What a switch moves a flag between, as a candidate's state is compared with them.
_A_FLAG_S_POSITIONS: Final = frozenset({flag_state_name(enabled=True),
                                        flag_state_name(enabled=False)})

REVIEW_THE_FIX: Final = "Review and merge the proposed fix"
# The item an incident whose fault is in another company's service is left
# as: ask whoever the register names to put it right, and to say why it went
# wrong. Its owner, name and host are the register's; its purpose is not said,
# since a register's purpose is no verb phrase to build a clause from.
ASK_THE_OWNER: Final = "Ask {owner} to restore {name} ({host}) and to say why it failed"
# The fix Code-Fix wrote and did not keep, since it helps only once code outside
# the repository changes too. Both halves, named by code: left to the model,
# write-ups asked for the change outside alone, and done alone it leaves the
# repository's half unwritten.
WRITE_THE_FIX_AGAIN: Final = ("Write the fix again: its change to the repository and the "
                              "change outside the repository that Code-Fix's reading names, "
                              "made together - Code-Fix kept none of the fix it wrote")
# The fix Code-Fix wrote that the repository would take no proposal of: opened
# from the branch it sits on, or written again where the branch was refused
# too. GitHub answered 500 to a pull request once, and the fix sat on its
# branch with no item asking anyone to open it.
OPEN_THE_UNPROPOSED_FIX: Final = ("Open a draft pull request from {branch} - Code-Fix wrote "
                                  "the fix there and could not open one")
WRITE_THE_FIX_ON_NO_BRANCH_AGAIN: Final = ("Write the fix again - Code-Fix wrote one and "
                                           "could not put it on a branch")
# When automatic sync an action left off goes back on, for the action item and
# the summary alike, and what it does until then and sooner, for the item alone:
# whoever turns it on reads the item, and the summary names the item by its label.
SYNC_GOES_BACK_ON: Final = "once its repository says what should run"
UNTIL_SYNC_IS_BACK_ON: Final = ("until then nothing merged reaches it, and turned on sooner "
                                "it puts back what the repository says, undoing what Argus "
                                "changed by hand")
TURN_SYNC_BACK_ON: Final = (f"Turn automatic sync of {{deployed_as}} back on "
                            f"{SYNC_GOES_BACK_ON} - {UNTIL_SYNC_IS_BACK_ON}")
# And where nobody can say whether it was turned off at all: looking comes first.
SEE_WHETHER_SYNC_IS_OFF: Final = (f"See whether automatic sync of {{deployed_as}} is off - Argus "
                                  f"may have turned it off, and nobody can say - and turn it back "
                                  f"on {SYNC_GOES_BACK_ON}: {UNTIL_SYNC_IS_BACK_ON}")

def detection_of(evidence: IncidentEvidence,
                 rule_waits: timedelta | None = None,
                 *,
                 rule_wait_unread: bool = False,
                 held_before_the_onset: bool | None = None,
                 memory_unread: bool = False) -> Detection:
    """When the alert fired, which rule fired it, and how long after the onset.

    No gap without an onset: the alert's own time is not when the service
    broke, and a gap measured from it would read as an alert that fired the
    moment the fault began. And what the alert said, under the label it is
    cited by, so a citation of it leads to a row.

    And how long the rule's condition must hold before it fires, as measured
    (`rule_waits`, `rule_wait_unread`): what a reader weighs the gap against.
    And whether the series bore out what an alert sooner than that claims
    (`held_before_the_onset`), which only the writer, holding the series, can
    say. And when Argus first posted about it where people could read it, as
    recorded, and whether a minute lacked the memory (`memory_unread`).
    """
    return Detection(
        alerted_at=evidence.alerted_at,
        rule=evidence.rule,
        onset_at=evidence.onset_at,
        gap=(evidence.alerted_at - evidence.onset_at
             if evidence.onset_at is not None else None),
        said=next(iter(the_alert_labelled(evidence)), None),
        rule_waits=rule_waits,
        rule_wait_unread=rule_wait_unread,
        held_before_the_onset=held_before_the_onset,
        first_told=evidence.first_told,
        memory_unread=memory_unread
    )


def the_alert_labelled(evidence: IncidentEvidence) -> list[CitedEvidence]:
    """What the alert said, under the label a step of the cause cites it by -
    or nothing, where its sender said nothing of its own.

    Evidence like the rest, and the first a chain's symptom rests on: the check
    that paged measured what it paged on. Its figures keep the names they are
    shown by (`figures`), so it is no part of the evidence whose figures are
    named after their labels.
    """
    if not evidence.alert_finding:
        return []

    return [CitedEvidence(label=label_of(ALERT_PREFIX, 1), text=evidence.alert_finding,
                          address=None)]


def logs_in_the_gap_of(evidence: IncidentEvidence,
                       measured: Measurements,
                       *,
                       serving_as_before: bool | None = None) -> LogsInTheGap | None:
    """What the service's own logs show of the stretch its metrics missed -
    `None` where they never stopped.

    Which rows reach in and how far, by the rule the brief tells it by
    (`labels_reaching_into`, `the_last_minute_logged_inside`), and where the
    reading of them ended, at the alert or past it.

    And `serving_as_before`, the model's reading of those rows - only where a
    row reaches in, since with none there is nothing for it to be a reading of.
    """
    since = measured.metrics_stopped_at
    if since is None:
        return None

    until = measured.metrics_resumed_at
    read_until = evidence.log_reading_ended
    labels = labels_reaching_into(evidence.log_entries, since, until)

    return LogsInTheGap(
        read=(bool(evidence.log_entries) or read_until is not None
              or bool(evidence.logs_narrowed_to)),
        labels=labels,
        reach_until=the_last_minute_logged_inside(evidence.log_entries, since, until),
        read_until=read_until,
        read_until_the_alert=read_until is not None and read_until == evidence.alerted_at,
        serving_as_before=serving_as_before if labels else None,
        narrowed_to=list(evidence.logs_narrowed_to)
    )


def impact_of(measured: Measurements,
              *,
              logs_in_the_gap: LogsInTheGap | None,
              latency_told: list[LatencyLevels],
              disproven: bool) -> Impact:
    """How long the service was broken, what kind of figure that is, and how
    bad it got - in failed requests, in how long requests took at each
    quantile `latency_told` holds, and in the series its rule pages on where
    that got worse - and what the logs show where the metrics stopped.

    `latency_told` is the latency the brief tells (`the_latency_told`), asked
    for rather than worked out again: the page and the brief tell one slowdown,
    and left off, one the brief tells would be said nowhere on the page.

    Metrics missing before a lower bound: metrics that stopped also never show a
    recovery, and a stretch the metrics carry nothing of is not one the
    service is known to have spent broken. Metrics that resumed end that
    stretch, which is then measured rather than a floor.

    `logs_in_the_gap` is asked for rather than defaulted: left off, a gap the
    logs reach into would be said with nothing of them. So is `disproven`:
    left off, an alarm there was none of is measured as an incident.

    A `disproven` alarm first: no stretch, no figure of one, and what the
    rule's series read over the minutes it claimed its condition held in.

    Whether any minute of the metrics came back at all, for the review: a
    window that came back empty is one Argus can collect no more of.
    """
    extent = the_extent(measured, disproven=disproven)
    if extent is ImpactExtent.DISPROVEN:
        return Impact(duration=timedelta(0),
                      extent=extent,
                      peak_error_rate=None,
                      error_rates=None,
                      rule_series_harm=None,
                      latency_harm=[],
                      logs_in_the_gap=None,
                      metrics_read=True,
                      before_the_alert=_the_rule_series_before_the_alert(measured))

    rates = measured.error_rates
    series = measured.rule_series

    return Impact(duration=timedelta(hours=measured.duration_in_hours),
                  extent=extent,
                  peak_error_rate=rates.at_its_worst if rates is not None else None,
                  requests_failed=rates.failed_requests if rates is not None else None,
                  error_rates=ErrorRateLevels(before=rates.baseline,
                                              while_broken=rates.while_broken,
                                              rose=rates.rose)
                  if rates is not None else None,
                  rule_series_harm=RuleSeriesHarm(before=series.baseline,
                                                  while_broken=series.while_broken,
                                                  at_its_worst=series.at_its_worst,
                                                  worse_when=series.worse_when,
                                                  line=series.line,
                                                  unit=measured.rule_watches.unit,
                                                  is_the_error_rate=(
                                                      measured.rule_watches.is_the_error_rate))
                  if series is not None and series.got_worse else None,
                  latency_harm=[LatencyHarm(quantile=latency.quantile,
                                            before=latency.baseline,
                                            while_broken=latency.while_broken,
                                            at_its_worst=latency.at_its_worst)
                                for latency in latency_told],
                  logs_in_the_gap=logs_in_the_gap,
                  metrics_read=measured.error_rates_unmeasured is not Unmeasured.NOTHING_READ)


def _the_rule_series_before_the_alert(measured: Measurements) -> RuleSeriesBeforeTheAlert | None:
    """What the rule's series read before the alert, in the unit its levels are
    said in elsewhere - `None` where it went unread."""
    read = measured.rule_series_before_the_alert
    if read is None:
        return None

    return RuleSeriesBeforeTheAlert(lowest=read.lowest,
                                    highest=read.highest,
                                    first_minute=read.first_minute,
                                    last_minute=read.last_minute,
                                    line=read.line,
                                    unit=measured.rule_watches.unit,
                                    is_the_error_rate=measured.rule_watches.is_the_error_rate)


def trigger_of(evidence: IncidentEvidence, measured: Measurements) -> Trigger | None:
    """The change the confirmed candidate blamed, dated where a change was read.

    The deploy its rollback took away, where that one is of what it blames
    (`_the_one_rolled_back`), whenever it was made. Otherwise:

    The latest change to that subject by the end of the onset, because a flag
    toggled last week and again this morning was triggered this morning, and one
    somebody switched back since was not triggered by that. A deploy made later
    too, where the metrics stopped (`_that_could_have_begun_it`). The latest of all
    where none came by then, or no onset was measured. Of a flag both switched and
    given to others, the latest of the kind the candidate says
    (`_of_the_kind_it_says`). A change is to the subject
    when it names the subject, or when it names a whole word of the state the
    candidate moved to: a deployment's subject is the investigation's wording
    about it, and the revision it blames is the state, not the subject - which
    can name the revision moved *from* as well (`the_changes_named`). A revision synced
    again while it ran changed nothing, and is dated by the deploy that put it
    out (`the_first_of_each_run`), or by the one that changed its settings alone.
    `None` where no candidate was confirmed, or the one confirmed named no
    subject: a refuted candidate
    is not a weaker trigger, and the document says none was established rather
    than offering the best of the rest. `None` too where the one confirmed
    names no change - no state it moved between, and no change read to it or
    carrying it - as a dependency that slowed does not: its subject alone is
    the candidate again, already among the hypotheses, and under "Trigger" it
    reads as a change somebody made.

    One exception, said as such: where nothing was confirmed and the leading
    candidate was never tested, whatever kept it so - its action only
    recommended, refused or never taken, none Argus can take answering it, or
    one taken and watched to no verdict - and a change read made what it
    blames, that change is the trigger, suspected: one naming
    it, or the deploy whose diff carried it. Never where the leader was
    refuted, and never on the candidate's word alone with no change read to
    point at.

    A candidate naming a deployed revision as its subject, with no states, is
    given the deploy's: the revision it put out, and the one it replaced - itself,
    where that deployment changed the settings alone. Left
    without them, the trigger says a deploy happened and not what it deployed.
    """
    confirmed = _the_confirmed(evidence.candidates)
    suspect = _the_untested_leader(evidence.candidates) if confirmed is None else None
    blamed = confirmed or suspect
    if blamed is None or blamed.subject is None:
        return None

    named = the_changes_named(blamed, evidence.changes)
    put_out = the_first_of_each_run(_the_deploys_among(evidence.changes))
    to_the_subject = [(position, change)
                      for position, change in enumerate(evidence.changes, start=1)
                      if change in named
                      and (change.kind is not ChangeKind.DEPLOY or change in put_out
                           or _changed_the_settings_alone(change, evidence))]
    found = _the_one_rolled_back(to_the_subject, blamed) or max(
        _of_the_kind_it_says(
            _that_could_have_begun_it(to_the_subject, evidence, measured) or to_the_subject,
            blamed.from_state, blamed.to_state),
        key=lambda each: each[1].occurred_at, default=None)
    latest = found[1] if found is not None else None

    carrier = (_the_deploy_that_carried(blamed, evidence, measured)
               if latest is None else None)
    moved = bool(blamed.from_state or blamed.to_state)
    if latest is None and carrier is None and (suspect is not None or not moved):
        return None

    dated = latest or (carrier[1] if carrier is not None else None)
    from_state, to_state = blamed.from_state, blamed.to_state
    if (not moved and latest is not None and latest.kind is ChangeKind.DEPLOY
            and latest.reference == the_change_it_is(blamed.subject, evidence.changes)):
        from_state, to_state = _the_revision_deployed_before(latest, evidence), latest.reference

    return Trigger(subject=blamed.subject,
                   from_state=from_state,
                   to_state=to_state,
                   changed_at=dated.occurred_at if dated else None,
                   kind=latest.kind if latest else None,
                   actor=dated.actor if dated else None,
                   suspected=suspect is not None,
                   carried_by=(label_of(PRODUCTION_CHANGE_PREFIX, carrier[0])
                               if carrier is not None else None),
                   dated_by=(label_of(PRODUCTION_CHANGE_PREFIX, found[0])
                             if found is not None else None))


def why_no_trigger(evidence: IncidentEvidence, measured: Measurements) -> NoTrigger | None:
    """Why the confirmed cause came to no trigger, where it did - `None` where
    nothing was confirmed, which "no trigger was established" says truly, and
    where there is a trigger.

    The first that holds, in this order: deploys read that changed what it
    blames, more than one that could have begun it or only after the onset -
    facts about what was read, which come before anything about what was not; a cause in another
    service, whose deploys are never read, named by the service it blames and
    not by what in it the cause names; a cause naming nothing; a deploy or a
    flag history unread or unanswered; the alerting service blamed whole; and,
    for a file, what the deploys read say of it, read in full or not.
    Anything else nothing read was tied to - and so is what a cause names in a
    file that a deploy read in full did change, where no line it changed was found
    to be of it: that the deploy left it alone is more than its diff says.

    Not told to the Postmortem Writer's model, whose brief says nothing where
    there is no trigger. It is on the page, though, and the synopsis's grounding
    judge is shown the page.
    """
    confirmed = _the_confirmed(evidence.candidates)
    if confirmed is None or trigger_of(evidence, measured) is not None:
        return None

    candidate = label_of(CANDIDATE_PREFIX, next(
        position for position, each in enumerate(evidence.candidates, start=1)
        if each is confirmed))
    subject = confirmed.subject
    carriers = _the_deploys_that_carried(confirmed, evidence)
    in_time = _that_could_have_begun_it(carriers, evidence, measured)

    if len(in_time) > 1:
        return NoTrigger(why=(WhyNoTrigger.CARRIED_BY_SEVERAL_BY_THE_ONSET
                              if evidence.onset_at is not None
                              and measured.metrics_stopped_at is None
                              else WhyNoTrigger.CARRIED_BY_SEVERAL),
                         candidate=candidate, subject=subject,
                         deploys=_the_labels_of(in_time))

    if carriers and not in_time:
        return NoTrigger(why=WhyNoTrigger.CARRIED_AFTER_THE_ONSET,
                         candidate=candidate, subject=subject,
                         deploys=_the_labels_of(carriers))

    if confirmed.faulting_service is not None and confirmed.faulting_service != evidence.service:
        return NoTrigger(why=WhyNoTrigger.ANOTHER_SERVICE_S_DEPLOYS_UNREAD,
                         candidate=candidate, service=confirmed.faulting_service)

    if subject is None:
        return NoTrigger(why=WhyNoTrigger.NAMES_NOTHING_SPECIFIC, candidate=candidate)

    if {evidence.deploys_reading, evidence.flags_reading} & _UNREAD:
        return NoTrigger(why=WhyNoTrigger.CHANGES_UNREAD, candidate=candidate)

    if subject == evidence.service:
        return NoTrigger(why=WhyNoTrigger.THE_SERVICE_ITSELF,
                         candidate=candidate, service=subject)

    path, _ = the_file_and_key(subject, _the_files_each_changed(evidence))
    if path is None:
        return NoTrigger(why=WhyNoTrigger.NOT_TIED, candidate=candidate, subject=subject)

    deploys = [(position, change) for position, change in enumerate(evidence.changes, start=1)
               if change.kind is ChangeKind.DEPLOY]
    if not deploys:
        return NoTrigger(why=WhyNoTrigger.NO_DEPLOYS_READ, candidate=candidate)

    # Only a listing of every file says anything of a file it leaves out.
    in_full = {read.revision: read.files for read in evidence.deployment_changes
               if read.lists_every_file}
    # A file named alone and changed was carried, so what is left names something in it.
    if any(read.path == path for _, change in deploys
           for read in in_full.get(change.reference, ())):
        return NoTrigger(why=WhyNoTrigger.NOT_TIED, candidate=candidate, subject=subject)

    partly = [(position, change) for position, change in deploys
              if change.reference not in in_full]
    if not partly:
        return NoTrigger(why=WhyNoTrigger.NO_DEPLOY_READ_CHANGED_IT,
                         candidate=candidate, subject=subject)

    if len(partly) == len(deploys):
        return NoTrigger(why=WhyNoTrigger.NO_DEPLOY_READ_IN_FULL,
                         candidate=candidate, deploys=_the_labels_of(partly))

    return NoTrigger(why=WhyNoTrigger.NOT_EVERY_DEPLOY_READ_IN_FULL,
                     candidate=candidate, subject=subject, deploys=_the_labels_of(partly))


# What came of reading a kind of change that leaves it unread: never asked for,
# or asked for and never answered. Changes made only since Argus acted were
# read, and are none of these.
_UNREAD: Final = frozenset({ChannelReading.NOT_ASKED, ChannelReading.UNANSWERED})


def _the_labels_of(changes: list[tuple[int, ChangeEvent]]) -> list[str]:
    """The labels the changes read go by, for those of them given by place."""
    return [label_of(PRODUCTION_CHANGE_PREFIX, position) for position, _ in changes]


def _changed_the_settings_alone(change: ChangeEvent, evidence: IncidentEvidence) -> bool:
    """Whether `change` is the deployment that was read to have replaced another of its
    own revision. By when it landed, since the changes hold every deployment of that
    revision, and the answer read is about one of them."""
    return change.kind is ChangeKind.DEPLOY and any(
        read.revision == change.reference
        and read.comparison is DeploymentComparison.SAME_REVISION
        and read.deployed_at == change.occurred_at
        for read in evidence.deployment_changes)


def _the_revision_deployed_before(deploy: ChangeEvent, evidence: IncidentEvidence) -> str | None:
    """The revision `deploy` replaced: the one the deploy just before it put
    out, which is what its own diff is compared against - or `None` where no
    deploy before it was read, since a revision nobody read is not guessed.
    Itself only where it changed the settings alone: deployed again with nothing
    changed, it replaced what came before that."""
    if _changed_the_settings_alone(deploy, evidence):
        return deploy.reference

    at = deploy.occurred_at
    before = [change for change in evidence.changes
              if change.kind is ChangeKind.DEPLOY and change.occurred_at < at
              and change.reference != deploy.reference]
    latest = max(before, key=lambda change: change.occurred_at, default=None)

    return latest.reference if latest is not None else None


def _the_deploy_that_carried(blamed: CandidateRecord,
                             evidence: IncidentEvidence,
                             measured: Measurements) -> tuple[int, ChangeEvent] | None:
    """The deploy that carried the setting the candidate blamed, and its place
    among the changes read - or `None` where not exactly one did.

    A setting is no change's reference, so what carried it is found in what each
    deploy changed (`change_attribution`), among those that could have begun the
    incident (`_that_could_have_begun_it`). Two such deploys and the diffs cannot
    say which, and a trigger credited to either would be a guess said as a finding.
    A confirmed rollback of one of them does say which (`_the_one_rolled_back`).
    """
    carriers = _the_deploys_that_carried(blamed, evidence)
    in_time = _that_could_have_begun_it(carriers, evidence, measured)

    return _the_one_rolled_back(carriers, blamed) or (
        in_time[0] if len(in_time) == 1 else None)


def _the_one_rolled_back(changes: list[tuple[int, ChangeEvent]],
                         blamed: CandidateRecord) -> tuple[int, ChangeEvent] | None:
    """The latest of `changes` that put out the revision a confirmed rollback took away,
    or `None` where none did.

    The service came back as that deploy was taken away, which outweighs the minute it was
    made in: where a deploy stopped the metrics, the onset is their last reading, and the
    deploy can be recorded after it."""
    if blamed.result != Verdict.CONFIRMED or blamed.took_away is None:
        return None

    return next((each for each in reversed(changes)
                 if each[1].kind is ChangeKind.DEPLOY
                 and each[1].reference == blamed.took_away), None)


def _the_deploys_that_carried(blamed: CandidateRecord,
                              evidence: IncidentEvidence) -> list[tuple[int, ChangeEvent]]:
    """Every deploy read whose diff carries what the candidate blamed, with its
    place among the changes read - whenever it was made."""
    carried = the_deploys_that_carried(
        blamed,
        _the_deploys_among(evidence.changes),
        _the_files_each_changed(evidence),
        by=None
    )

    return [(position, change) for position, change in enumerate(evidence.changes, start=1)
            if change in carried]


def _the_deploys_among(changes: Sequence[ChangeEvent]) -> list[ChangeEvent]:
    return [change for change in changes if change.kind is ChangeKind.DEPLOY]


def _the_files_each_changed(evidence: IncidentEvidence) -> Mapping[str, Sequence[FileRead]]:
    """The files each deploy looked into changed, by its revision."""
    return {read.revision: read.files for read in evidence.deployment_changes}


def _that_could_have_begun_it(changes: list[tuple[int, ChangeEvent]],
                              evidence: IncidentEvidence,
                              measured: Measurements) -> list[tuple[int, ChangeEvent]]:
    """Those of `changes` made by the end of the onset (`the_end_of_the_onset`)
    - every one where none was measured. With its minute where the onset is
    dated to one: a deploy a few seconds into the minute it broke began it.

    And every deploy made by the alert, where the metrics stopped: the onset is then
    their last reading, and the deploy that stopped them was made after it. None after
    the alert began what it already reports, a person's fix or Argus's rollback included."""
    return [(position, change) for position, change in changes
            if evidence.onset_at is None
            or change.occurred_at <= the_end_of_the_onset(evidence.onset_at)
            or (measured.metrics_stopped_at is not None
                and change.kind is ChangeKind.DEPLOY
                and change.occurred_at <= evidence.alerted_at)]


def _of_the_kind_it_says(changes: list[tuple[int, ChangeEvent]],
                         *states: str | None) -> list[tuple[int, ChangeEvent]]:
    """`changes` without the flag changes of the kind `states` do not say, where that
    leaves any: ON and OFF are what a switch moves between, and anything else is who gets
    the flag. Every one of them where no state is said. Dated by the other kind, a flag
    that went from off to on would have gone so at a minute it was on already."""
    said = [state for state in states if state]
    if not said:
        return changes

    spoken_of = (ChangeKind.FLAG_TOGGLE
                 if all(state.upper() in _A_FLAG_S_POSITIONS for state in said)
                 else ChangeKind.FLAG_AUDIENCE)

    return [(position, change) for position, change in changes
            if change.kind not in FLAG_KINDS or change.kind is spoken_of] or changes


def what_it_came_to(verdict: str | None, progress: ActionProgress) -> str:
    """An action's verdict as the resolution and the brief both say it - a
    stopped one as not judged, which is what it was, or as not taken where a
    person ended the incident before the action was done. One spelling, so the
    model writes from the words the page shows.

    Not taken only where the row says the action ended before its write: a
    claim nobody answered may have been made, so its stop is not judged."""
    if verdict is None:
        return NoVerdict.NO_VERDICT_RECORDED.value

    if verdict == Verdict.STOPPED:
        return NOT_TAKEN if progress.its_change_was_made() is False else NOT_JUDGED

    return verdict


def resolution_of(evidence: IncidentEvidence) -> list[ResolutionStep]:
    """Every action taken, in order, with what it came to and whether it stands
    - and the candidate it was for, under that candidate's label.

    And whether it left automatic sync off: until somebody turns it back on,
    nothing merged reaches the service. Marked apart from the outcome, which is
    cited wherever the action is - said inside it, the sync would be said in
    every place that cites the action.

    And every refusal to act, in its place among them: declining an action is
    how an incident ended as much as taking one is. Said and dated as the
    timeline's line says it, with nothing to put back, and under no label -
    the labels count the actions, which is what the prose cites.
    """
    taken = [
        ResolutionStep(at=action.taken_at,
                       action=action.action,
                       by=ARGUS,
                       has_a_way_back=action.has_a_way_back,
                       outcome=(f"{what_it_came_to(action.verdict, action.progress)}, "
                                f"{action.standing}"),
                       came_to=what_it_came_to(action.verdict, action.progress),
                       standing=action.standing,
                       label=label_of(ACTION_PREFIX, position),
                       sync_left_off=action.paused_sync_of is not None,
                       left_behind_known=action.left_behind_known,
                       candidate=(label_of(CANDIDATE_PREFIX, action.candidate)
                                  if action.candidate is not None else None))
        for position, action in enumerate(evidence.actions, start=1)
    ]
    declined = [
        ResolutionStep(at=evidence.timeline[refused.line].at,
                       action=said_of_a_line(evidence.timeline[refused.line]),
                       by=ARGUS,
                       has_a_way_back=False,
                       outcome=NOT_TAKEN,
                       came_to=NOT_TAKEN,
                       standing=None,
                       label=None,
                       sync_left_off=False,
                       refused=refused.refusal,
                       # Refused before anything was asked of anybody.
                       left_behind_known=True,
                       candidate=_the_label_it_names(evidence.timeline[refused.line]))
        for refused in evidence.refusals
    ]

    return sorted([*taken, *declined], key=lambda step: step.at)


def _the_label_it_names(entry: TimelineEntry) -> str | None:
    """The label of the candidate a line acted for, as `said_of_a_line` says
    it - `None` where the line names none."""
    if entry.for_candidate is None:
        return None

    return label_of(CANDIDATE_PREFIX, entry.for_candidate.place + 1)


def hypotheses_of(evidence: IncidentEvidence) -> list[HypothesisConsidered]:
    """Every candidate formed, with what became of it - untried ones included,
    and candidates that are one cause shown once (`causes_of`).

    A row standing for several carries each of them in its own words, mode and
    confidence, and which one's test decided it: shown as the row's own, one
    candidate's figures read as another's.
    """
    return [a_hypothesis_of(cause) for cause in causes_of(evidence.candidates)]


def a_hypothesis_of(cause: OneCause) -> HypothesisConsidered:
    """One cause as the document's row of it.

    Public because the brief says a cause standing for several the way the row
    does, and says what became of each through the row's own `result_of`.
    """
    became = cause.became

    return HypothesisConsidered(summary=cause.lead.summary,
                                confidence=cause.lead.confidence,
                                result=became.said,
                                became=became,
                                label=cause.label,
                                also=cause.also,
                                members=[CandidateConsidered(label=label,
                                                             summary=candidate.summary,
                                                             confidence=candidate.confidence,
                                                             failure_mode=candidate.failure_mode)
                                         for label, candidate in cause.members]
                                if cause.also else [],
                                decided_by=cause.decided_by if cause.also else None)


@dataclass(frozen=True)
class OneCause:
    """Candidates that are one cause, first formed first, each under its label."""

    members: tuple[tuple[str, CandidateRecord], ...]

    @property
    def label(self) -> str:
        """The label the cause is listed under: its first-formed candidate's."""
        return self.members[0][0]

    @property
    def also(self) -> list[str]:
        """The labels of the rest, which it is listed under too."""
        return [label for label, _ in self.members[1:]]

    @property
    def lead(self) -> CandidateRecord:
        """The first-formed candidate, whose words the cause is said in."""
        return self.members[0][1]

    @property
    def decided(self) -> CandidateRecord:
        """The candidate whose test says what became of the cause - the first
        tested, or the lead where none was."""
        return next((candidate for _, candidate in self.members if candidate.tested), self.lead)

    @property
    def decided_by(self) -> str | None:
        """The label of the candidate whose test says what became of the cause
        - `None` where none was tested."""
        return next((label for label, candidate in self.members if candidate.tested), None)

    @property
    def became(self) -> WhatBecame:
        """What became of the cause: its verdict, or that it was never tried or
        its action not taken - and why, where its row recorded it - or tried and
        never judged, or tried with no verdict on file, or not known whether
        tried at all.

        The why because the gate writes on the row why it held the test back,
        and "never tried" alone left a reader to guess whether the
        investigation ran out or Argus declined."""
        if not self.decided.tested:
            progress = self.decided.progress
            made = None if progress is None else progress.its_change_was_made()

            # Acted on and never measured - a person ended the incident while
            # the service was watched, or no look at it was answered. Tried,
            # so never "never tried". With no verdict on file at all, the
            # worker died with the change made - during the wait, or with it
            # owed back after a refutation - and nobody knows whether a
            # verdict was reached.
            if made is True:
                return WhatBecame(no_verdict=(NoVerdict.TRIED_NOT_JUDGED
                                              if self.decided.verdict_recorded
                                              else NoVerdict.TRIED_NO_VERDICT_RECORDED))

            # Claimed, and nothing said since - the walk should never leave a
            # claim at that before a write-up is written, and a claim nobody
            # could answer reads the same. Either may have changed the service,
            # so never "never tried" either.
            if progress is not None and made is None:
                return WhatBecame(no_verdict=NoVerdict.NOT_KNOWN_WHETHER_TRIED)

            return WhatBecame(no_verdict=(NoVerdict.ACTION_NOT_TAKEN if made is False
                                          else NoVerdict.NEVER_TRIED),
                              why=self.decided.result or None)

        # A tested row's result is the verdict its test reached - the walk
        # writes nothing else on one.
        if not self.decided.result:
            return WhatBecame(no_verdict=NoVerdict.NO_VERDICT_RECORDED)

        return WhatBecame(verdict=Verdict(self.decided.result))


def causes_of(candidates: list[CandidateRecord]) -> list[OneCause]:
    """The candidates as the causes they are, in the order formed, each under its
    label: candidates blaming the same move of the same subject are one cause,
    and listed apart they read as two the investigation weighed.

    Only where the record agrees they are one - at most one tested, or all
    tested to the same verdict. Two tested apart are two findings, and one row
    would show one verdict and hide the other. A candidate naming no subject
    blames nothing anybody can compare, and is a cause of its own.
    """
    by_move: dict[tuple[str | None, ...], list[tuple[int, str, CandidateRecord]]] = {}
    for position, candidate in enumerate(candidates, start=1):
        label = label_of(CANDIDATE_PREFIX, position)
        # A flag's states in one spelling: the model words them afresh each
        # round, and "off" beside "OFF" is one state rather than two causes.
        move = ((candidate.subject,
                 said_as_a_state(candidate.from_state), said_as_a_state(candidate.to_state))
                if candidate.subject is not None else (label,))
        by_move.setdefault(move, []).append((position, label, candidate))

    causes: list[tuple[int, OneCause]] = []
    for members in by_move.values():
        verdicts = {candidate.result for _, _, candidate in members if candidate.tested}
        together = [members] if len(verdicts) <= 1 else [[member] for member in members]
        causes += [(group[0][0],
                    OneCause(tuple((label, candidate) for _, label, candidate in group)))
                   for group in together]

    return [cause for _, cause in sorted(causes, key=lambda placed: placed[0])]


def whose_sync_was_left_off(evidence: IncidentEvidence) -> list[str]:
    """What the platform calls each service whose automatic sync an action left off,
    once, in the order they were first left so."""
    return list(dict.fromkeys(action.paused_sync_of for action in evidence.actions
                              if action.paused_sync_of is not None))


def whose_sync_may_be_off(evidence: IncidentEvidence) -> list[str]:
    """What the platform calls each service whose automatic sync an action may have
    left off and nobody can say, once - and none another action is known to have left off,
    which is said as that."""
    known = whose_sync_was_left_off(evidence)

    return list(dict.fromkeys(action.may_have_paused_sync_of for action in evidence.actions
                              if action.may_have_paused_sync_of is not None
                              and action.may_have_paused_sync_of not in known))


def record_action_items_of(evidence: IncidentEvidence,
                           back_to_normal_at: datetime | None) -> list[ActionItem]:
    """The action items the record implies, numbered from `AI-1`.

    What brought recovery is done, and is Argus's. The fix proposed, the fix
    written and not kept, the fix written and proposed nowhere
    (`the_unproposed_fix_item`), asking whoever runs a failed service of
    another company's to restore it (`the_owner_item`), and the action Argus
    declined are open, and nobody's: Argus edits no item after the document is written, so whoever
    takes one on does so somewhere else. An action that did not help is in the
    resolution and is not left to do.

    The fix prevents a recurrence where the service is known back
    (`back_to_normal_at` - the metrics show it, or a person reported it over),
    and is a mitigation where it is not: merging it is then what ends the
    incident. Not read off a confirmed action, because an incident can be over
    without one - a flap back before a refuted action, or a person's report.

    Automatic sync an action left off is open too, once for each service:
    until somebody turns it back on, nothing merged reaches the service. After
    the fix, because the fix is what should arrive when it is. Where nobody can
    say whether an action left it off, seeing whether it did is the item.

    Numbered here, before the model is asked, so the model's contributing
    factors can name these and its own proposals follow on.
    """
    the_fix_is = (ActionItemType.PREVENT if back_to_normal_at is not None
                  else ActionItemType.MITIGATE)
    unproposed = the_unproposed_fix_item(evidence)
    implied = [
        *(_an_item(ActionItemType.MITIGATE, action.action, owner=ARGUS,
                   status=ActionItemStatus.DONE)
          for action in evidence.actions if action.verdict == Verdict.CONFIRMED),
        *([_an_item(the_fix_is, REVIEW_THE_FIX, tracking=evidence.pull_request.url)]
          if evidence.pull_request is not None else []),
        *([_an_item(the_fix_is, WRITE_THE_FIX_AGAIN)]
          if evidence.fix_needs_code_outside else []),
        *([_an_item(the_fix_is, unproposed)] if unproposed is not None else []),
        *(_an_item(ActionItemType.MITIGATE, TURN_SYNC_BACK_ON.format(deployed_as=deployed_as))
          for deployed_as in whose_sync_was_left_off(evidence)),
        *(_an_item(ActionItemType.MITIGATE,
                   SEE_WHETHER_SYNC_IS_OFF.format(deployed_as=deployed_as))
          for deployed_as in whose_sync_may_be_off(evidence)),
        *([_an_item(ActionItemType.MITIGATE, the_owner_item(evidence.whose_service_failed))]
          if evidence.whose_service_failed is not None else []),
        *([_an_item(ActionItemType.MITIGATE, evidence.recommended_action)]
          if evidence.recommended_action is not None else [])
    ]

    return [item.model_copy(update={"number": action_item_number(position)})
            for position, item in enumerate(implied, start=1)]


def the_owner_item(dependency: ServiceDependency) -> str:
    """The item asking whoever runs a failed service to restore it."""
    return ASK_THE_OWNER.format(owner=dependency.owner, name=dependency.name,
                                host=dependency.host)


def the_unproposed_fix_item(evidence: IncidentEvidence) -> str | None:
    """The item a fix Code-Fix wrote and could propose nowhere is left as, or
    `None` where no such fix was written: open its pull request from the
    branch it is on, or write it again where it is on none."""
    reading = evidence.code_reading
    if reading is None or not reading.unproposed:
        return None

    if reading.branch_written is None:
        return WRITE_THE_FIX_ON_NO_BRANCH_AGAIN

    return OPEN_THE_UNPROPOSED_FIX.format(branch=reading.branch_written)


def timeline_of(evidence: IncidentEvidence, measured: Measurements) -> list[TimelineEntry]:
    """The narration in order, each line under the label the prompt cited it
    by, with the four markers placed by code.

    The onset is marked as where the metrics stopped, where they carry no
    minute from it on (`metrics_stopped_at`): what it dates then is the
    metrics stopping, and the service may have gone on serving as before. And
    where they resumed (`metrics_resumed_at`), the end is said as that: what
    showed the service back to normal was the metrics coming back.

    Three of the markers are rows of their own, because nobody said them: the
    onset and the end are properties of the metrics, and the alert is what the
    line about it reacts to. The fourth is on the line that took the action
    credited with the recovery, which already says what was done, by whom and
    when - a row of the marker's own would say the same action twice.

    An end a person reported (`reported_by`) is on the line of their report
    instead, for the fourth marker's reason - and because a row of its own
    would say the service was back to normal, which is the metrics' word for an
    end they never showed.

    The end is where the service was measured back to normal
    (`back_to_normal_at`) rather than the recorded recovery: the document's
    duration ends there, and a timeline ending somewhere else would contradict
    the figure beside it. The end says when it came before the action credited
    with it (`back_before_the_action`), since the order of the two markers is
    otherwise left to be noticed.

    A marker whose moment is unknown is left out rather than placed near where
    it probably was - and so is the mitigation's where no line says it, since
    its only other moment is the row's claim, written before anything was done.
    At the same moment, the onset's and the alert's rows sort before the lines,
    because the line is the reaction: the alert fired, and Argus received it.
    The end sorts after them, because it is the effect: the action was taken,
    and the service was back. The two share an instant exactly: the end is set
    to the credited action's moment, and that moment is the `at` of the line
    that took it, not the action row's own time. Read off the row instead, the
    end would fall a fraction of a second before the line and sort ahead of it
    again.
    """
    back_to_normal_at = measured.back_to_normal_at
    resolution = evidence.resolution if measured.reported_by is not None else None
    reported = resolution.line if resolution is not None else None
    if resolution is not None:
        ended = f"{resolution.by} reported the incident resolved"
    elif measured.metrics_resumed_at is not None:
        ended = "the metrics resumed, showing the service back to normal"
    elif measured.back_before_the_action:
        ended = "the service was back to normal, before the action credited with it"
    else:
        ended = "the service was back to normal"
    markers = [
        *([_a_marker(evidence.onset_at, TimelineMarker.METRICS_STOP, "the metrics stopped")
           if measured.metrics_stopped_at is not None else
           _a_marker(evidence.onset_at, TimelineMarker.IMPACT_BEGINS, "the incident began")]
          if evidence.onset_at is not None else []),
        _a_marker(evidence.alerted_at, TimelineMarker.DETECTED,
                  f"{evidence.alert_title} fired"),
        *([_a_marker(back_to_normal_at, TimelineMarker.IMPACT_ENDS, ended)]
          if back_to_normal_at is not None and reported is None else [])
    ]

    credited = evidence.credited_action
    marked = {
        **({credited.line: TimelineMarker.MITIGATION_APPLIED}
           if credited is not None and credited.line is not None else {}),
        **({reported: TimelineMarker.IMPACT_ENDS} if reported is not None else {})
    }
    narration = [entry.model_copy(update={"label": label,
                                          "text": said_of_a_line(entry),
                                          "marker": marked.get(position, entry.marker)})
                 for position, (entry, label) in enumerate(
                     zip(evidence.timeline,
                         labels_of_the_narration(evidence.timeline),
                         strict=True))]

    return sorted([*markers, *narration], key=_in_order)


def said_of_a_line(entry: TimelineEntry) -> str:
    """A line of the narration as the document and the prompt both say it: as
    it was written, except a line that formed candidates, which names them by
    the labels their rows go by.

    Said in full, such a line repeats every candidate's paragraph, which the
    hypotheses considered show under its label already - so the model would
    read each one twice with nothing to say the two are one, and a reader of
    the page would read it twice beside the row it is.

    And a line acting for a candidate, which names it by its label too: in
    the narration's words, "candidate cause #3" beside a row and a resolution
    saying C3 reads as two candidates.
    """
    label = _the_label_it_names(entry)
    if entry.for_candidate is not None and label is not None:
        return entry.text.replace(entry.for_candidate.said_as, label)

    if not entry.candidates:
        return entry.text

    formed = len(entry.candidates)
    labels = ", ".join(label_of(CANDIDATE_PREFIX, position + 1) for position in entry.candidates)

    return f"Formed {formed} candidate cause{'s' if formed != 1 else ''}, best first: {labels}"


def as_the_timeline_shows_it(entry: TimelineEntry, shorts: Mapping[str, str],
                             pull_request: OpenedPullRequest | None) -> TimelineEntry:
    """A line of the narration as the document's timeline shows it
    (`said_as_the_document_shows`): each revision in `shorts` said short, the
    fix by its name, and every name quoted in brackets as code - for a sentence
    code says in a row's words, which would otherwise say the row as only the
    model is told it. A line from outside the walk is shown as it was written,
    as the timeline shows it.

    `shorts` are the timeline's: each revision a change read that can be
    opened names whole, and its short form."""
    if entry.outside_the_walk:
        return entry

    named = {pull_request.url: pull_request.name} if pull_request is not None else {}

    return entry.model_copy(update={"text": said_as_the_document_shows(entry.text, shorts,
                                                                       named)})


def said_as_a_clause(entry: TimelineEntry) -> str:
    """A line of the narration as a sentence goes on with it, after a span or a
    class of change: whoever said it, then the line as the narration says it
    going on - "the Mitigator restarted io-pricing", "Argus moved on to
    C2" (`as_a_clause`). A part of Argus takes "the"; Argus and a person go by their
    names, and a person unnamed goes by "a person". No full stop: the sentence
    it goes into ends it.
    """
    said = as_a_clause(written_now(entry.kind), said_of_a_line(entry))

    if entry.who is None:
        return said

    who = (f"the {entry.who}" if entry.who in THE_PARTS_OF_ARGUS
           else A_PERSON.lower() if entry.who == A_PERSON else entry.who)

    return f"{who} {said}"


def labels_of_the_narration(timeline: list[TimelineEntry]) -> list[str]:
    """Each line's label, in order: the walk's lines counted as `T`, and the
    lines outside the walk counted apart as `XW`."""
    counted = {NARRATION_PREFIX: 0, OUTSIDE_THE_WALK_PREFIX: 0}
    labels = []

    for entry in timeline:
        prefix = OUTSIDE_THE_WALK_PREFIX if entry.outside_the_walk else NARRATION_PREFIX
        counted[prefix] += 1
        labels.append(label_of(prefix, counted[prefix]))

    return labels


def _in_order(entry: TimelineEntry) -> tuple[datetime, int]:
    """When it happened, and then which comes first at that moment: a marker's
    own row the lines react to, then the lines, as they were said, then the end
    of the impact, which is what a line at its moment brought about.

    A marker's own row by its having no label, not by its carrying a marker: a
    line the mitigation marks is still a line, and sorted as a marker it would
    jump ahead of the line said before it at the same instant."""
    if entry.label is not None:
        return entry.at, 1

    return entry.at, 2 if entry.marker is TimelineMarker.IMPACT_ENDS else 0


def _a_marker(at: datetime, marker: TimelineMarker, text: str) -> TimelineEntry:
    return TimelineEntry(at=at, who=None, text=text, marker=marker, kind=None, channel=None,
                         rules_out="", may_rule_out=True, put_back="")


def _an_item(kind: ActionItemType,
             text: str,
             owner: str | None = None,
             tracking: str | None = None,
             status: ActionItemStatus = ActionItemStatus.OPEN) -> ActionItem:
    """An item not yet numbered - its number is its place in the whole list."""
    return ActionItem(number="", text=text, type=kind, owner=owner,
                      tracking=tracking, status=status)


def a_put_back_left_the_harm(evidence: IncidentEvidence,
                             back_to_normal_at: datetime | None) -> bool:
    """Whether the walk put a change back when it did not help while nothing
    ended the harm - the service not known back, and no action confirmed.

    Put back, the change is as it was before the action, and the harm goes on.
    Left to the model, the item that stops it until the fault is fixed was left
    out of one write-up in four, while the same write-up's own still_at_risk
    said the harm went on."""
    return (back_to_normal_at is None
            and any(action.put_back for action in evidence.actions)
            and not any(action.verdict == Verdict.CONFIRMED for action in evidence.actions))


def _the_confirmed(candidates: list[CandidateRecord]) -> CandidateRecord | None:
    confirmed = [candidate for candidate in candidates
                 if candidate.tested and candidate.result == Verdict.CONFIRMED]

    return confirmed[0] if confirmed else None


def _the_untested_leader(candidates: list[CandidateRecord]) -> CandidateRecord | None:
    return candidates[0] if candidates and not candidates[0].tested else None
