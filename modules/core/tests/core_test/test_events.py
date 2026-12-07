"""What Argus says about its own work, and the one rule that says on it.

An event is an account of something that happened - it names the incident, the
moment, and enough of the values involved that somebody reading it months later
needs nothing but the event. The rule is that publishing one can never change
what Argus decides, which here means it cannot fail a caller either.

Where an event carries a word from a vocabulary this system already names, it
carries the value rather than the spelling: a reader that has to know which of
four words means "it worked" is a reader that will one day match none of them.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import get_args

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from core import RunLost
from core.events import (
    ActionRefused,
    AgentInvoked,
    CandidateSelected,
    ChangeUndone,
    DeploymentChangesRead,
    FixAttempted,
    IncidentEvent,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    MitigationResumed,
    Narrator,
    OfferExpired,
    PersonWrote,
    PlacementRecorded,
    PlatformUnavailable,
    Publisher,
    QuestionAnswered,
    ResolutionOffered,
    RetrievalRequested,
    SimilarIncidentsRecalled,
    StatusChanged,
    VerdictReached,
    WithdrawalOffered,
    parse_event,
    parse_stored_event,
    publish,
    the_escalations,
)
from core.ids import new_id
from core.models import (
    DEPLOYMENT_PLATFORM,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    ActionIdentity,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    IncidentStatus,
    Meaning,
    PodPlacement,
    RecalledIncident,
    RecordedPlacement,
    Reference,
    Report,
    ReportChannel,
    Side,
    Standing,
    WhatWasTried,
    the_actions_through,
)
from core.models.action import Verdict
from core.models.actor import Actor
from core.models.fix import FixOutcome
from core.models.pull_request import OpenedPullRequest
from core.models.reading import RetrievalChannel
from core.models.refusal import Refusal
from core.models.undone import Undone
from core.stored import FIRST_SHAPE, SHIPPED, NewerShape, Shapes, Stored, Upcaster
from core.telemetry import ARGUS_INCIDENT_ID
from pydantic import ValidationError

SOME_WINDOW_START = "2026-08-30T10:02:00Z"
SOME_WINDOW_END = "2026-08-30T10:12:00Z"
# A spelling no `ActionType` has. Named rather than written inline so the case
# reads as being about the vocabulary rather than about one typo.
SOME_KIND_NOBODY_DECLARED = "drain-node"
SOME_REVISION = "7c3ca00"
# What one deploy changed, claiming to list every file: one file, its patch.
SOME_DIFF = DeploymentChanges(
    sides=[Side(files=[FileRead(path="deploy/values-production.yaml", status="modified",
                                patch=["+  model: v2"])])],
    lists_every_file=True
)
# The kinds that say, without their line, that it supports no rule-out - what
# the service did, when the incident began, what Argus made of it, and a
# request, whose line decides by what it asked for - mirroring the events' own
# `kind`s. Every other kind says it may.
THE_KINDS_THAT_RULE_NOTHING_OUT = frozenset({
    "metrics-retrieved", "logs-retrieved", "onset-detected", "anchored-on-the-alarm",
    "hypothesis-formed", "candidate-selected", "candidates-reordered", "retrieval-requested",
    "step-run-again"
})
SOME_LOG_LINE = "some log line"
# What a step from an event's shape to the next one adds, where no release has
# shipped a step: a line no event here is published with, so an event carrying
# it was brought up through the step and not read as it was stored.
A_LINE_A_STEP_WROTE = "written by the step to the next shape"
# A kind of event no release of this one publishes - as a newer release's
# would read to it.
SOME_KIND_NO_RELEASE_PUBLISHES = "some-kind-of-event-yet-to-come"
# A text a log read may be narrowed to: only the lines containing it.
SOME_TEXT_TO_NARROW_TO = "ZeroDivisionError"
# A request for the logs and the read that answered it, each asking for every
# line - and each narrowed to the lines containing `SOME_TEXT_TO_NARROW_TO`.
# Built as the module loads, since the cases below are parametrized by them.
A_REQUEST_FOR_EVERY_LINE = RetrievalRequested(incident_id=new_id(),
                                              channel=RetrievalChannel.LOGS,
                                              window_start=SOME_WINDOW_START,
                                              window_end=SOME_WINDOW_END)
A_READ_OF_EVERY_LINE = LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                                     window_end=SOME_WINDOW_END, lines=[SOME_LOG_LINE])
A_NARROWED_REQUEST = RetrievalRequested(incident_id=new_id(),
                                        channel=RetrievalChannel.LOGS,
                                        window_start=SOME_WINDOW_START,
                                        window_end=SOME_WINDOW_END,
                                        containing=SOME_TEXT_TO_NARROW_TO)
A_NARROWED_READ = LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                                window_end=SOME_WINDOW_END, lines=[SOME_LOG_LINE],
                                containing=SOME_TEXT_TO_NARROW_TO)


@pytest.mark.unit
def test_an_event_names_the_incident_it_belongs_to() -> None:
    # An event that cannot be attributed to an incident is a line in a log
    # file, which is what the system already had and could not read.
    some_incident_id = new_id()

    Scenario() \
        .given(some_incident_id) \
        .when(lambda: AgentInvoked(incident_id=some_incident_id,
                                   agent=Actor.INVESTIGATOR)) \
        .then(_it_belongs_to(some_incident_id))


@pytest.mark.unit
def test_an_event_knows_when_it_happened_without_being_told() -> None:
    # The moment is the event's own, taken where it is built - a caller that
    # had to supply it could supply the wrong one, and a narration ordered by
    # when rows were written is a narration of the database's day.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: AgentInvoked(incident_id=dont_care_incident,
                                   agent=Actor.INVESTIGATOR)) \
        .then(_it_is_stamped())


@pytest.mark.unit
def test_a_retrieval_names_its_channel_and_both_bounds_of_its_window() -> None:
    # "Argus looked at the logs" is not readable; "Argus looked at the logs
    # between 10:02 and 10:12" is. A window with one bound is a window nobody
    # can check the answer against.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: RetrievalRequested(
            incident_id=dont_care_incident,
            channel=RetrievalChannel.LOGS,
            window_start=SOME_WINDOW_START,
            window_end=SOME_WINDOW_END
        )) \
        .then(all_of(_it_asked_about(RetrievalChannel.LOGS),
                     _it_asked_between(SOME_WINDOW_START, SOME_WINDOW_END)))


@pytest.mark.unit
def test_a_retrieval_that_returned_carries_what_came_back() -> None:
    # The whole point of storing the payload: the page shows what Argus read,
    # not what the log store happens to hold when somebody opens the page.
    the_lines_it_read = [
        "2026-08-30T10:03:00Z ERROR io-shop: division by zero",
        "2026-08-30T10:03:00Z INFO io-shop: monthly-spend-feature=on"
    ]

    Scenario() \
        .given(the_lines_it_read) \
        .when(lambda: LogsRetrieved(
            incident_id=new_id(),
            window_start=SOME_WINDOW_START,
            window_end=SOME_WINDOW_END,
            lines=the_lines_it_read
        )) \
        .then(_it_carries(the_lines_it_read))


@pytest.mark.unit
def test_a_stored_event_is_read_back_as_the_event_that_was_published() -> None:
    Scenario() \
        .given(
            published := _some_logs_retrieved()
        ) \
        .when(lambda: parse_stored_event(published.kind, SHIPPED.current(published.kind),
                                         published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_stored_event_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on: the row is at the shape
    # this release writes, which that release reads as one step behind.
    Scenario() \
        .given(
            published := _some_logs_retrieved(),
            one_step_on := _a_release_one_step_on(published.kind, _a_step_adding_a_line)
        ) \
        .when(lambda: parse_stored_event(published.kind, SHIPPED.current(published.kind),
                                         published.model_dump(mode="json"), one_step_on)) \
        .then(_it_carries([SOME_LOG_LINE, A_LINE_A_STEP_WROTE]))


@pytest.mark.unit
@pytest.mark.parametrize("published", [A_REQUEST_FOR_EVERY_LINE, A_READ_OF_EVERY_LINE],
                         ids=["the-request", "the-read"])
def test_a_log_read_stored_before_one_could_be_narrowed_is_read_as_asking_for_every_line(
        published: RetrievalRequested | LogsRetrieved) -> None:
    # Stored in the first shape, which had no `containing`: every read then
    # asked for every line, and is read back as having asked for them.
    Scenario() \
        .given(stored := published.model_dump(mode="json", exclude={"containing"})) \
        .when(lambda: parse_stored_event(published.kind, FIRST_SHAPE, stored)) \
        .then(_it_was_narrowed_to(None))


@pytest.mark.unit
@pytest.mark.parametrize("published", [A_NARROWED_REQUEST, A_NARROWED_READ],
                         ids=["the-request", "the-read"])
def test_a_narrowed_log_read_is_read_back_narrowed_to_the_text_it_asked_for(
        published: RetrievalRequested | LogsRetrieved) -> None:
    # The text kept, so the account says the read left lines out, and which.
    Scenario() \
        .given(published) \
        .when(lambda: parse_stored_event(published.kind, SHIPPED.current(published.kind),
                                         published.model_dump(mode="json"))) \
        .then(all_of(_it_was_narrowed_to(SOME_TEXT_TO_NARROW_TO),
                     _it_is(published)))


@pytest.mark.unit
@pytest.mark.parametrize("published", [A_NARROWED_REQUEST, A_NARROWED_READ],
                         ids=["the-request", "the-read"])
def test_a_log_read_stored_in_a_shape_after_the_one_this_release_writes_is_newer(
        published: RetrievalRequested | LogsRetrieved) -> None:
    # Written by a newer release, which knows something about a log read this
    # one does not: waited for, rather than read without it.
    Scenario() \
        .given(the_shape_after_this_release_s := SHIPPED.current(published.kind) + 1) \
        .when(attempting(lambda: parse_stored_event(published.kind,
                                                    the_shape_after_this_release_s,
                                                    published.model_dump(mode="json")))) \
        .then(an_error_was_raised(NewerShape))


@pytest.mark.unit
def test_a_stored_event_of_a_kind_this_release_does_not_publish_is_newer() -> None:
    # Not a row nobody can read: a release adding a kind of event is the
    # commonest way one writes what an older reader cannot, and the release
    # that knows the kind reads it - so a reader waits for it rather than
    # passing over it.
    Scenario() \
        .given(
            dont_care_row := _some_logs_retrieved().model_dump(mode="json")
        ) \
        .when(attempting(lambda: parse_stored_event(SOME_KIND_NO_RELEASE_PUBLISHES,
                                                    FIRST_SHAPE, dont_care_row))) \
        .then(an_error_was_raised(NewerShape))


@pytest.mark.unit
def test_an_event_read_back_is_the_event_that_was_published() -> None:
    # It is written to a table and read out again, and what comes back has to
    # be the same kind of thing it went in as - otherwise every reader is left
    # matching on strings to work out what it is holding.
    Scenario() \
        .given(
            published := LogsRetrieved(
                incident_id=new_id(),
                window_start=SOME_WINDOW_START,
                window_end=SOME_WINDOW_END,
                lines=["some log line"]
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_what_a_deployment_changed_reads_back_as_it_was_read() -> None:
    # The write-up reads the diff from the account rather than from a transcript
    # it does not hold, so every line has to come back as it went in.
    Scenario() \
        .given(
            published := DeploymentChangesRead(
                incident_id=new_id(),
                revision="7c3ca00",
                said=["Deployment of revision 7c3ca00 to io-shop, compared against "
                      "1a2b3c4 - the revision deployed before it.",
                      "modified deploy/values-production.yaml",
                      "  -  model: v1",
                      "  +  model: v2"]
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
@pytest.mark.parametrize("comparison", [DeploymentComparison.NOT_DEPLOYED,
                                        DeploymentComparison.NOTHING_BEFORE_IT])
def test_an_answer_with_no_comparison_behind_it_that_names_no_service_is_refused(
        comparison: DeploymentComparison) -> None:
    # Every reader but the model says such an answer in its own words, of the
    # service whose history was read - and one naming none would say it of
    # nothing. Only a comparison may name none, as every event written before
    # the service was carried does.
    Scenario() \
        .given(comparison) \
        .when(attempting(lambda: DeploymentChangesRead.model_validate({
            "incident_id": new_id(),
            "revision": "7c3ca00",
            "said": ["dont care"],
            "comparison": comparison
        }))) \
        .then(_it_was_refused())


@pytest.mark.unit
def test_what_a_deployment_changed_reads_back_with_its_sides() -> None:
    # The sides are what the walk and the write-up ask which files a deploy
    # changed, so they come back from the account as they went in - beside the
    # lines the model read, not instead of them.
    Scenario() \
        .given(
            published := _a_read_of(SOME_DIFF)
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(_it_is(published),
                     _it_names_the_files([changed.path for changed in SOME_DIFF.files])))


@pytest.mark.unit
def test_an_event_stored_before_its_sides_were_carried_claims_to_list_no_file() -> None:
    # Its lines name files no reader can find in it, so claiming to list every
    # file would let a reader say of each that no deploy changed it. Stored as
    # such a row was: the claim made, and no sides beside it.
    Scenario() \
        .given(
            stored := _a_read_of(SOME_DIFF).model_dump(mode="json", exclude={"sides"})
        ) \
        .when(lambda: parse_event(stored)) \
        .then(all_of(_it_lists_every_file(claimed=False), _it_names_the_files([])))


@pytest.mark.unit
def test_an_unavailable_platform_carries_what_it_took_away() -> None:
    # Self-describing, which is what every event here is for: an incident read
    # months later is read without the code that published it, so a platform's
    # name alone would leave the reader to work out which of Argus's actions
    # went with it - from a mapping that may have changed since.
    #
    # Carried rather than derived, even though the mapping is right there. The
    # two are the same answer today and the event is the one that has to stay
    # true: a sixth mitigation added next year changes what the platform carries
    # *now*, and must not change what an incident from last year says it carried
    # then.
    Scenario() \
        .given(
            published := PlatformUnavailable(
                incident_id=new_id(),
                platform=DEPLOYMENT_PLATFORM,
                actions_unavailable=the_actions_through(DEPLOYMENT_PLATFORM)
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(
            _it_is(published),
            _it_took_away([
                RESTART_SERVICE, ROLL_BACK_DEPLOYMENT, SCALE_OUT, PIN_AUTOSCALER,
                PIN_TO_ACCELERATOR
            ])
        ))


@pytest.mark.unit
def test_an_unavailable_platform_refuses_an_action_kind_nobody_declared() -> None:
    # The vocabulary already has a name in this codebase, so the event carries
    # the value rather than the spelling - and a kind nobody declared is refused
    # where it is read rather than reaching a renderer that cannot match it.
    #
    # Read back rather than built, because a row is where such a value comes
    # from: nothing in Python can hand this field an undeclared kind without the
    # type checker objecting first, and the case worth holding is the one where a
    # spelling that was legal when it was written no longer is.
    Scenario() \
        .given(SOME_KIND_NOBODY_DECLARED) \
        .when(attempting(lambda: parse_event({
            "kind": "platform-unavailable",
            "id": new_id(),
            "incident_id": new_id(),
            "at": "2026-08-30T10:02:00Z",
            "platform": DEPLOYMENT_PLATFORM,
            "actions_unavailable": [SOME_KIND_NOBODY_DECLARED]
        }))) \
        .then(_it_was_refused())


@pytest.mark.unit
def test_a_verdict_is_one_of_the_answers_mitigation_gives() -> None:
    # The vocabulary already has a name in this codebase. Carried as the value,
    # an outcome nobody defined is refused where it is published rather than
    # reaching a page that compares spellings and quietly matches none of them.
    some_word_that_is_not_a_verdict = "probably"

    Scenario() \
        .given(some_word_that_is_not_a_verdict) \
        .when(attempting(lambda: VerdictReached.model_validate({
            "incident_id": new_id(),
            "hypothesis_id": None,
            "outcome": some_word_that_is_not_a_verdict
        }))) \
        .then(_it_was_refused())


@pytest.mark.unit
def test_a_verdict_read_back_is_the_answer_it_was_published_as() -> None:
    # Written as its own spelling and read back as the value, so what a reader
    # holds can be compared rather than recognised.
    Scenario() \
        .given(
            published := VerdictReached(incident_id=new_id(),
                                        hypothesis_id=None,
                                        outcome=Verdict.CONFIRMED)
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(_it_is(published), _its_verdict_is(Verdict.CONFIRMED)))


@pytest.mark.unit
def test_a_refusal_is_one_of_the_reasons_the_gate_gives() -> None:
    # Two rejections reach the same status for different reasons - nothing to
    # do at all, or something to do that could not be undone - and a reader has
    # to know which. Carried as the value, a third reason nobody defined is
    # refused here rather than reaching a page that matches no case.
    some_word_that_is_not_a_refusal = "vibes"

    Scenario() \
        .given(some_word_that_is_not_a_refusal) \
        .when(attempting(lambda: ActionRefused.model_validate({
            "incident_id": new_id(),
            "hypothesis_id": new_id(),
            "refusal": some_word_that_is_not_a_refusal
        }))) \
        .then(_it_was_refused())


@pytest.mark.unit
def test_a_recall_that_names_no_incident_is_refused() -> None:
    # The event exists to say memory found something, so a recall naming nothing
    # is not a quieter version of it - it is the case the publisher stays silent
    # on. Refused in the type rather than left to that one caller's guard,
    # because the narrator reads the nearest incident off the front of the list:
    # a row read back through `parse_event` with an empty one raises on the
    # incident page and in the postmortem, a long way from whoever wrote it.
    no_incidents_at_all: list[RecalledIncident] = []

    Scenario() \
        .given(no_incidents_at_all) \
        .when(attempting(lambda: SimilarIncidentsRecalled.model_validate({
            "incident_id": new_id(),
            "recalled": no_incidents_at_all
        }))) \
        .then(_it_was_refused())


@pytest.mark.unit
def test_a_recall_read_back_says_what_each_incident_tried() -> None:
    # What the walk was shown is the line's whole content beyond an id: read
    # back without it, the line names an incident and nothing a reader can use.
    published = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[RecalledIncident(incident_id=new_id(), tried=[
            WhatWasTried(identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                                                 subject="some-flag"),
                         verdict=Verdict.REFUTED)])])

    Scenario() \
        .given(published) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(the_answer_was(published))


@pytest.mark.unit
def test_a_refusal_read_back_names_the_candidate_it_refused() -> None:
    # The autonomy boundary holding is the single most important line Argus
    # publishes, and a refusal loose of the candidate it refused cannot be read
    # against the explanation it belonged to.
    some_candidate = new_id()

    Scenario() \
        .given(
            published := ActionRefused(
                incident_id=new_id(),
                hypothesis_id=some_candidate,
                refusal=Refusal.NOT_A_GENERIC_MITIGATION
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_change_put_back_reads_back_as_what_became_of_it() -> None:
    # Three answers, not two: restored, left as somebody else found it, or a
    # flag nobody could read. A withdrawal is only honest while the account can
    # tell them apart, so the outcome travels as the value.
    Scenario() \
        .given(
            published := ChangeUndone(
                incident_id=new_id(),
                subject="some-flag",
                outcome=Undone.LEFT_AS_FOUND,
                detail="somebody else has changed it since"
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_resumed_attempt_reads_back_as_the_verdict_it_caught_up_with() -> None:
    # A walk restarted after the verdict was written, reading it off the row.
    # The account says so, because an incident whose story simply skips from a
    # taken action to a conclusion reads as one that lost a step.
    Scenario() \
        .given(
            published := MitigationResumed(
                incident_id=new_id(),
                hypothesis_id=new_id(),
                outcome=Verdict.REFUTED
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(_it_is(published), _its_verdict_is(Verdict.REFUTED)))


@pytest.mark.unit
def test_a_candidate_selected_reads_back_as_the_one_now_under_test() -> None:
    # Which explanation is being tested now is not derivable from the ranked
    # list: the walk skips candidates it cannot act on, so a reader following
    # along has no way to guess which one this attempt is about.
    Scenario() \
        .given(
            published := CandidateSelected(
                incident_id=new_id(),
                hypothesis_id=new_id(),
                candidate_number=2
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_candidate_selected_stored_with_its_words_still_reads_back() -> None:
    # An event written when the move carried the candidate's summary and
    # confidence: the account it belongs to is read whole, so one line that
    # failed to parse would take the incident's page and write-up with it.
    some_move = CandidateSelected(incident_id=new_id(), hypothesis_id=new_id())

    Scenario() \
        .given(
            stored := {**some_move.model_dump(mode="json"),
                       "summary": "the checkout flag was toggled on",
                       "confidence": 0.72}
        ) \
        .when(lambda: parse_event(stored)) \
        .then(_it_is(some_move))


@pytest.mark.unit
def test_a_recorded_placement_reads_back_with_the_onset_it_was_recorded_against() -> None:
    # The placement means nothing without the minute it was read against: which
    # pods started at the onset is the whole of what it is published for, and a
    # reader months later has the event and not the walk.
    Scenario() \
        .given(
            published := PlacementRecorded(
                incident_id=new_id(),
                placement=RecordedPlacement(
                    onset=datetime(2026, 10, 8, 9, 30, tzinfo=UTC),
                    pods=(
                        PodPlacement(
                            pod="io-shop-7d9c4f8b6-x2k9p",
                            node="gpu-a100-0",
                            accelerator="NVIDIA-A100-SXM4-40GB",
                            started_at=datetime(2026, 10, 8, 9, 29, 30, tzinfo=UTC)
                        ),
                    )
                )
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_status_change_a_person_reported_reads_back_with_who_how_and_what_they_said() -> None:
    # A person's ending is the one status change Argus did not decide, so who
    # made it, where they said it and what they added travel with the change
    # itself - the account is where a reader looks, months later, without the
    # page that took the report.
    the_report = Report(
        by="some person",
        channel=ReportChannel.ARGUS_UI,
        note="rolled the flag back by hand"
    )

    Scenario() \
        .given(
            published := StatusChanged(
                incident_id=new_id(),
                to_status=IncidentStatus.RESOLVED,
                reported=the_report
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(_it_is(published), _it_was_reported_as(the_report)))


@pytest.mark.unit
@pytest.mark.parametrize("published", [
    PersonWrote(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        text="rolled the flag back by hand, we're fine"
    ),
    MessageUnderstood(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        meaning=Meaning.RESOLVE
    ),
    ResolutionOffered(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        person_name="some person",
        said="rolled the flag back by hand, we're fine"
    ),
    ResolutionOffered(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        person_name=None,
        said="rolled the flag back by hand, we're fine"
    ),
    WithdrawalOffered(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        person_name="some person",
        said="stop, I've got this one"
    ),
    WithdrawalOffered(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        person_id="some-person-id",
        person_name=None,
        said="stop, I've got this one"
    ),
    OfferExpired(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message")
    ),
    LeadWeighed(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        standing=Standing.SUPPORTED,
        reason="the checkout flag moved at the onset"
    ),
    QuestionAnswered(
        incident_id=new_id(),
        message=Reference(source="some-chat", kind="some-kind", value="some-message"),
        answer="The checkout flag was reverted at 12:12, and errors fell after it."
    )
], ids=["person-wrote", "message-understood", "resolution-offered", "offered-to-nobody-named",
        "withdrawal-offered", "withdrawal-offered-to-nobody-named", "offer-expired",
        "lead-weighed", "question-answered"])


def test_what_a_person_wrote_and_what_argus_made_of_it_read_back_as_published(
        published: IncidentEvent) -> None:
    # A person's words are the one input to an incident Argus did not produce,
    # so they travel whole - who, where, and exactly what - as does what Argus
    # took them to mean, what it offered to do about it, and how it weighed
    # what it was told. The thread and the timeline say all of it from these
    # alone, and a field lost on the way is a line that says less than happened.
    Scenario() \
        .given(published) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_status_change_stored_before_anybody_reported_one_reads_back_naming_nobody() -> None:
    # Every row written before a person could be named has no such field. It
    # must still read, and read as Argus's own move rather than as a report
    # from somebody whose name was lost.
    stored_without_a_reporter = StatusChanged(
        incident_id=new_id(),
        to_status=IncidentStatus.ESCALATED
    ).model_dump(mode="json", exclude={"reported"})

    Scenario() \
        .given(stored_without_a_reporter) \
        .when(lambda: parse_event(stored_without_a_reporter)) \
        .then(_nobody_reported_it())


@pytest.mark.unit
def test_an_event_reaches_the_publisher_it_was_given() -> None:
    everything_published: list[IncidentEvent] = []
    an_event = AgentInvoked(incident_id=new_id(), agent=Actor.MITIGATION)

    Scenario() \
        .given(everything_published) \
        .when(lambda: publish(an_event, publisher=everything_published.append)) \
        .then(_what_was_published(everything_published, [an_event]))


@pytest.mark.unit
def test_a_publisher_that_fails_does_not_fail_the_work_it_was_describing() -> None:
    # The account of the work is never part of the work. An incident that
    # would have resolved must resolve even when nobody could write down that
    # it was resolving.
    Scenario() \
        .given(a_failing_publisher := _a_publisher_having_a_bad_day()) \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR),
            publisher=a_failing_publisher
        ))) \
        .then(_nothing_was_raised())


@pytest.mark.unit
def test_publishing_reaches_nobody_by_default() -> None:
    # A component publishes whether or not anything is listening, and nothing
    # about its behaviour changes either way. The default is where that is
    # true by construction.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=dont_care_incident, agent=Actor.INVESTIGATOR)
        ))) \
        .then(_nothing_was_raised())


@pytest.mark.unit
def test_what_a_holding_narrator_says_reaches_nobody_until_it_is_released() -> None:
    # For an account true only once something later is decided: a read the
    # model may yet not be shown says it was read only if it was shown.
    everything_published: list[IncidentEvent] = []
    held, dont_care_release = Narrator(new_id(), everything_published.append).holding()

    Scenario() \
        .given(everything_published) \
        .when(lambda: held.say(AgentInvoked, agent=Actor.INVESTIGATOR)) \
        .then(_the_agents_invoked_were(everything_published, []))


@pytest.mark.unit
def test_what_a_holding_narrator_said_is_published_in_order_once_released() -> None:
    # Where the narrator it was taken from would have published it, for the
    # incident that one narrates.
    everything_published: list[IncidentEvent] = []
    some_incident = new_id()
    held, release = Narrator(some_incident, everything_published.append).holding()

    Scenario() \
        .given(
            calling(lambda: held.say(AgentInvoked, agent=Actor.INVESTIGATOR)),
            calling(lambda: held.say(AgentInvoked, agent=Actor.MITIGATION))
        ) \
        .when(release) \
        .then(all_of(
            _the_agents_invoked_were(everything_published,
                                     [Actor.INVESTIGATOR, Actor.MITIGATION]),
            _every_event_is_about(everything_published, some_incident)
        ))


@pytest.mark.unit
def test_the_fix_argus_looked_for_is_said_however_it_turned_out() -> None:
    # Code-Fix is the one step whose whole outcome is invisible in the status:
    # a mitigated incident is mitigated whether a fix was proposed, was not
    # warranted, or could not be proposed at all. Nothing else in the log
    # distinguishes those, so without this event "Argus looked at the code and
    # found nothing" and "Argus could not reach the repository" reach a reader
    # looking identical - and one of them is somebody's to go and fix.
    #
    # The outcome travels as the value rather than as a sentence, for the
    # reason a verdict does: three answers this system already names, and a
    # reader matching on prose is a reader who will one day match none of them.
    some_incident_id = new_id()
    the_proposal = OpenedPullRequest(number=7, url="https://example.invalid/pull/7",
                                     branch="argus/fix-abc")

    Scenario() \
        .given(some_incident_id) \
        .when(
            lambda: FixAttempted(incident_id=some_incident_id,
                                 outcome=FixOutcome.PROPOSED,
                                 pull_request=the_proposal,
                                 detail="dont care what it said")
        ) \
        .then(
            all_of(
                _it_belongs_to(some_incident_id),
                _it_reports(FixOutcome.PROPOSED),
                _it_carries_the_proposal(the_proposal)
            )
        )


@pytest.mark.unit
def test_a_fix_that_was_not_possible_is_not_a_fix_that_was_not_warranted() -> None:
    # Two outcomes with no pull request between them, and they mean opposite
    # things: one is a verdict on the code, the other is a repository somebody
    # can go and repair before asking again. A reader told only that there is
    # no proposal cannot tell which happened.
    Scenario() \
        .given(some_incident_id := new_id()) \
        .when(
            lambda: FixAttempted(incident_id=some_incident_id,
                                 outcome=FixOutcome.NOT_POSSIBLE,
                                 pull_request=None,
                                 detail="the repository refused the branch")
        ) \
        .then(
            all_of(
                _it_reports(FixOutcome.NOT_POSSIBLE),
                _it_carries_the_proposal(None)
            )
        )


@pytest.mark.unit
def test_the_escalations_are_argus_s_own_moves_to_escalated_and_nothing_else() -> None:
    # How an incident Argus could not end was handed over: its own move, said
    # once here for the page's head and the postmortem alike - two copies of the
    # rule are two answers to whether it escalated. A person's report never
    # moves an incident there, and one that did would not be Argus handing over.
    some_incident = new_id()

    Scenario() \
        .given(
            argus_s_move := StatusChanged(incident_id=some_incident,
                                          to_status=IncidentStatus.ESCALATED),
            recorded := [
                StatusChanged(incident_id=some_incident,
                              to_status=IncidentStatus.INVESTIGATING),
                argus_s_move,
                StatusChanged(incident_id=some_incident,
                              to_status=IncidentStatus.ESCALATED,
                              reported=Report(by="some person",
                                              channel=ReportChannel.ARGUS_UI))
            ]
        ) \
        .when(
            lambda: the_escalations(recorded)
        ) \
        .then(
            the_answer_was([argus_s_move])
        )


@pytest.mark.unit
def test_a_fix_attempt_is_read_back_as_what_it_was_published_as() -> None:
    # The log is read by a page, a relay and a postmortem, none of which
    # published it. A row that came back as a dictionary would have every one
    # of them matching on strings to work out what happened.
    an_attempt = FixAttempted(incident_id=new_id(),
                              outcome=FixOutcome.NOT_WARRANTED,
                              pull_request=None,
                              detail="no code-level fix was warranted")

    Scenario() \
        .given(an_attempt) \
        .when(lambda: parse_event(an_attempt.model_dump(mode="json"))) \
        .then(_it_reports(FixOutcome.NOT_WARRANTED))


@pytest.mark.unit
def test_what_code_fix_said_of_the_code_is_read_back_with_the_attempt() -> None:
    # The one account of the mechanism the walk holds, read by the write-up.
    Scenario() \
        .given(
            published := FixAttempted(incident_id=new_id(),
                                      outcome=FixOutcome.NOT_WARRANTED,
                                      detail="dont care",
                                      explanation="the fault is in what was deployed, not the code")
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_publisher_that_fails_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # Swallowed so the work goes on, and said so the gap in the account is
    # found from the log rather than by somebody noticing a page with a line
    # missing. It names the incident itself: an alert being acknowledged is
    # published before any work on the incident has put it in the baggage.
    some_incident = new_id()

    Scenario() \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=some_incident, agent=Actor.INVESTIGATOR),
            publisher=_a_publisher_having_a_bad_day()
        ))) \
        .then(
            one_record_was_logged(caplog, "core.events", logging.WARNING,
                                  "event could not be published",
                                  values={"event": "AgentInvoked",
                                          ARGUS_INCIDENT_ID: some_incident},
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_publisher_told_the_run_was_lost_is_not_swallowed() -> None:
    # Not a subscriber having a bad day: the run the event is about is another
    # claim's now, and a walk that published past it would go on writing an
    # account nobody will settle - so the walk is told, as every other write
    # would tell it.
    Scenario() \
        .when(attempting(lambda: publish(
            AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR),
            publisher=_a_publisher_told_the_run_was_lost()
        ))) \
        .then(
            an_error_was_raised(RunLost)
        )


@pytest.mark.unit
def test_every_kind_says_whether_its_line_may_support_a_rule_out() -> None:
    # A document saying a cause was ruled out may rest that on a line only where
    # the line's kind says it can. Asserted as the set of kinds that say they
    # cannot, over every kind there is, so a kind added later that forgets to
    # say so is named here rather than quietly able to support nothing.
    Scenario() \
        .given(every_kind := get_args(get_args(IncidentEvent.__value__)[0])) \
        .when(lambda: {kind.model_fields["kind"].default for kind in every_kind
                       if not kind.MAY_RULE_OUT}) \
        .then(_they_are(THE_KINDS_THAT_RULE_NOTHING_OUT))


@pytest.mark.unit
@pytest.mark.parametrize(("channel", "may_rule_out"), [
    (RetrievalChannel.CHANGES, True),
    (RetrievalChannel.LOGS, False),
    (RetrievalChannel.METRICS, False)
], ids=["changes", "logs", "metrics"])
def test_a_request_may_support_a_rule_out_only_where_it_asked_for_changes(
        channel: RetrievalChannel, *, may_rule_out: bool) -> None:
    # A request for changes is half of a read that found none, and is said with
    # it. A request for the logs or the metrics asks after what the service did,
    # which rules nothing out whatever comes back.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: RetrievalRequested(incident_id=dont_care_incident,
                                         channel=channel).may_rule_out) \
        .then(the_answer_was(may_rule_out))


@pytest.mark.unit
@pytest.mark.parametrize(("an_event", "may_rule_out"), [
    (AgentInvoked(incident_id=new_id(), agent=Actor.INVESTIGATOR), True),
    (LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                   window_end=SOME_WINDOW_END, lines=[]), False)
], ids=["a-kind-that-may", "a-kind-that-never-does"])
def test_an_event_says_what_its_kind_says_of_a_rule_out(an_event: IncidentEvent,
                                                       *, may_rule_out: bool) -> None:
    Scenario() \
        .given(an_event) \
        .when(lambda: an_event.may_rule_out) \
        .then(the_answer_was(may_rule_out))


def _they_are(expected: frozenset[str]) -> Assertion[set[str]]:
    def assertion(kinds: set[str]) -> bool:
        if kinds != expected:
            raise AssertionError(
                f"Expected exactly these kinds to rule nothing out: {sorted(expected)}, got "
                f"{sorted(kinds)} - missing {sorted(expected - kinds)}, unexpected "
                f"{sorted(kinds - expected)}."
            )

        return True

    return assertion


def _a_publisher_told_the_run_was_lost() -> Publisher:
    """A subscriber whose store refused the write for a lost run."""
    def refused(dont_care_event: IncidentEvent) -> None:
        raise RunLost("a newer claim holds this run")

    return refused


def _a_publisher_having_a_bad_day() -> Publisher:
    """A subscriber that throws on everything it is handed."""
    def raise_on_everything(dont_care_event: IncidentEvent) -> None:
        raise RuntimeError("the subscriber is having a bad day")

    return raise_on_everything


def _a_verdict_in(read_back: object) -> VerdictReached | MitigationResumed:
    """What came back, as the type it was published as - or the failure to be.

    Read here rather than asserted in three places: every claim below about a
    verdict starts by holding one, and a reader that got something else has
    already learned the only thing worth reporting.

    Two kinds carry one. A verdict is reached once and a resumed walk reads the
    same answer back off the row, so an assertion about the answer is the same
    assertion either way.
    """
    if not isinstance(read_back, VerdictReached | MitigationResumed):
        raise AssertionError(f"Expected a verdict, got [{type(read_back).__name__}].")

    return read_back


def _it_belongs_to(incident_id: str) -> Assertion[IncidentEvent]:
    def assertion(event: IncidentEvent) -> bool:
        if event.incident_id != incident_id:
            raise AssertionError(
                f"Expected it about [{incident_id}], it is about [{event.incident_id}]."
            )

        return True

    return assertion


def _it_is_stamped() -> Assertion[IncidentEvent]:
    def assertion(event: IncidentEvent) -> bool:
        if event.at is None:
            raise AssertionError("Expected the event to know when it happened, it has no moment.")

        return True

    return assertion


def _it_asked_about(channel: RetrievalChannel) -> Assertion[RetrievalRequested]:
    def assertion(requested: RetrievalRequested) -> bool:
        if requested.channel is not channel:
            raise AssertionError(
                f"Expected it to ask about [{channel}], it asked about [{requested.channel}]."
            )

        return True

    return assertion


def _it_asked_between(start: str, end: str) -> Assertion[RetrievalRequested]:
    def assertion(requested: RetrievalRequested) -> bool:
        asked = (requested.window_start, requested.window_end)
        if asked != (start, end):
            raise AssertionError(f"Expected the window {(start, end)}, got {asked}.")

        return True

    return assertion


def _some_logs_retrieved() -> LogsRetrieved:
    return LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                         window_end=SOME_WINDOW_END, lines=[SOME_LOG_LINE])


def _a_step_adding_a_line(raw: Stored) -> Stored:
    """Passes on anything it cannot add a line to, as a shipped step does."""
    if not isinstance(raw, dict) or not isinstance(lines := raw["lines"], list):
        return raw

    return {**raw, "lines": [*lines, A_LINE_A_STEP_WROTE]}


def _a_release_one_step_on(kind: str, step: Upcaster) -> Shapes:
    """The shapes a release shipping `step` after every step this one ships
    would read with - so a row this release writes is one step behind there."""
    return Shapes(upcasters={**SHIPPED.upcasters,
                             kind: [*SHIPPED.upcasters.get(kind, ()), step]})


def _it_was_narrowed_to(expected: str | None) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if not isinstance(read_back, RetrievalRequested | LogsRetrieved):
            raise AssertionError(f"Expected a log read, got [{type(read_back).__name__}].")

        if read_back.containing != expected:
            raise AssertionError(f"Expected the read narrowed to [{expected}], got "
                                 f"[{read_back.containing}].")

        return True

    return assertion


def _it_carries(lines: list[str]) -> Assertion[LogsRetrieved]:
    def assertion(retrieved: LogsRetrieved) -> bool:
        if retrieved.lines != lines:
            raise AssertionError(f"Expected it to carry {lines}, it carries {retrieved.lines}.")

        return True

    return assertion


def _it_is(published: IncidentEvent) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if read_back != published:
            raise AssertionError(f"Expected [{published}], got [{read_back}].")

        return True

    return assertion


def _a_read_of(changes: DeploymentChanges) -> DeploymentChangesRead:
    """What the Investigator publishes on reading what `SOME_REVISION` changed:
    the lines the model read, the sides they were said from, and the claim."""
    return DeploymentChangesRead(incident_id=new_id(), revision=SOME_REVISION,
                                 said=changes.said, sides=changes.sides,
                                 lists_every_file=changes.lists_every_file)


def _it_names_the_files(paths: list[str]) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if not isinstance(read_back, DeploymentChangesRead):
            raise AssertionError(f"Expected what a deployment changed, got [{read_back}].")

        named = [changed.path for changed in read_back.files]
        if named != paths:
            raise AssertionError(f"Expected it to name the files {paths}, it names {named}.")

        return True

    return assertion


def _it_lists_every_file(*, claimed: bool) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if not isinstance(read_back, DeploymentChangesRead):
            raise AssertionError(f"Expected what a deployment changed, got [{read_back}].")

        if read_back.lists_every_file is not claimed:
            raise AssertionError(f"Expected it to claim to list every file: {claimed}, "
                                 f"it claims {read_back.lists_every_file}.")

        return True

    return assertion


def _it_was_reported_as(expected: Report) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        reported = getattr(read_back, "reported", None)

        if reported != expected:
            raise AssertionError(
                f"Expected the status change to carry the report [{expected}], "
                f"it carries [{reported}]."
            )

        return True

    return assertion


def _nobody_reported_it() -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if not isinstance(read_back, StatusChanged) or read_back.reported is not None:
            raise AssertionError(
                f"Expected a status change naming nobody as having reported it, "
                f"got [{read_back}]."
            )

        return True

    return assertion


def _its_verdict_is(expected: Verdict) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        outcome = _a_verdict_in(read_back).outcome
        if outcome is not expected:
            raise AssertionError(f"Expected [{expected!r}], got [{outcome!r}].")

        return True

    return assertion


def _it_was_refused() -> Assertion[Exception | None]:
    """A value the event cannot carry does not become an event.

    Said of the event rather than of any one field, because four cases ask it: a
    verdict nothing defines, a refusal nothing defines, a recall naming no
    incident, and an action kind nothing declares. A message naming one of those
    and a reader chasing the failure would start at the wrong field.

    Refused where it is built rather than where it is read: an event that reached
    the log carrying something nothing recognises is one every reader afterwards
    has to decide what to do about.
    """
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ValidationError):
            raise AssertionError(
                f"Expected the event refused where it was built, got [{raised}]."
            )

        return True

    return assertion


def _what_was_published(published: list[IncidentEvent],
                        expected: list[IncidentEvent]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if published != expected:
            raise AssertionError(f"Expected {expected} published, got {published}.")

        return True

    return assertion


def _the_agents_invoked_were(published: list[IncidentEvent],
                             agents: list[Actor]) -> Assertion[object]:
    """Which agents the published events say were invoked, in the order they
    were published - and that nothing else was."""
    def assertion(_: object) -> bool:
        invoked = [event.agent if isinstance(event, AgentInvoked) else event
                   for event in published]

        if invoked != agents:
            raise AssertionError(f"Expected {agents} invoked, in that order, got {invoked}.")

        return True

    return assertion


def _every_event_is_about(published: list[IncidentEvent], incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        about = {event.incident_id for event in published}

        if about != {incident_id}:
            raise AssertionError(f"Expected every event about [{incident_id}], got {about}.")

        return True

    return assertion


def _nothing_was_raised() -> Assertion[Exception | None]:
    """Publishing answers rather than throwing, whatever the subscriber does."""
    def assertion(raised: Exception | None) -> bool:
        if raised is not None:
            raise AssertionError(
                f"Expected the work to survive, got [{type(raised).__name__}]: {raised}."
            )

        return True

    return assertion


def _it_reports(outcome: FixOutcome) -> Assertion[IncidentEvent]:
    """Which of the three things happened, as the value rather than the word."""
    def assertion(event: IncidentEvent) -> bool:
        reported = getattr(event, "outcome", None)
        if reported != outcome:
            raise AssertionError(
                f"Expected the attempt to report [{outcome}], got [{reported}]."
            )

        return True

    return assertion


def _it_carries_the_proposal(
    proposal: OpenedPullRequest | None
) -> Assertion[IncidentEvent]:
    """The address a person goes to, or nothing where there is nowhere to go."""
    def assertion(event: IncidentEvent) -> bool:
        carried = getattr(event, "pull_request", None)
        if carried != proposal:
            raise AssertionError(
                f"Expected the attempt to carry [{proposal}], got [{carried}]."
            )

        return True

    return assertion


def _it_took_away(expected: list[str]) -> Assertion[IncidentEvent]:
    def assertion(event: IncidentEvent) -> bool:
        took_away = getattr(event, "actions_unavailable", None)

        if took_away != expected:
            raise AssertionError(
                f"Expected the event to say {expected} went with the platform, "
                f"it says {took_away}."
            )

        return True

    return assertion
