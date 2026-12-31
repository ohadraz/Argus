"""An event read back off the log is the event that was published.

It is written to a table and read out again by a page, a relay and a
postmortem, none of which published it - so what comes back has to be the same
kind of thing it went in as, carrying the same values, whatever shape it was
stored in. And the one rule said of the stream as a whole: which of its status
changes were Argus handing an incident over.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from conversation_contract import Meaning, Report, ReportChannel, Standing
from core import new_id, parse_iso
from core.models import IncidentStatus, Reference
from core.stored import (
    FIRST_SHAPE,
    NOT_RECORDED,
    NewerShape,
    NotRecorded,
    Shapes,
    Stored,
    Upcaster,
    known,
)
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    FlagChange,
    PodPlacement,
    RecordedPlacement,
    RevisionPages,
    RevisionSource,
    RolloutAccount,
    RolloutProgress,
    Side,
)
from fix_contract import FixOutcome
from incident_events import (
    EVENT_SHAPES,
    ActionRefused,
    CandidateSelected,
    ChangesRetrieved,
    ChangeUndone,
    DeploymentChangesRead,
    FixAttempted,
    FlagChangesRetrieved,
    IncidentEvent,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    MitigationResumed,
    OfferExpired,
    PersonWrote,
    PlacementRecorded,
    PlatformUnavailable,
    QuestionAnswered,
    RecalledIncident,
    ResolutionOffered,
    RetrievalRequested,
    RolloutRead,
    SimilarIncidentsRecalled,
    StatusChanged,
    VerdictReached,
    WithdrawalOffered,
    parse_event,
    parse_stored_event,
    the_escalations,
)
from investigation_contract import RetrievalChannel
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    ActionIdentity,
    Refusal,
    Undone,
    Verdict,
    WhatWasTried,
    the_actions_through,
)

from incident_events_test.framework.assertions import it_carries, it_reports, it_was_refused
from incident_events_test.framework.events import (
    SOME_LOG_ENTRY,
    SOME_WINDOW_END,
    SOME_WINDOW_START,
)

# A spelling no `ActionType` has. Named rather than written inline so the case
# reads as being about the vocabulary rather than about one typo.
SOME_KIND_NOBODY_DECLARED = "drain-node"
# The shape a refusal had while the metrics going unread was no reason for one.
BEFORE_THE_METRICS_COULD_BE_UNREAD = FIRST_SHAPE + 1
SOME_REVISION = "7c3ca00"
SOME_FLEET_SIZE = 3
# What one deploy changed, claiming to list every file: one file, its patch.
SOME_DIFF = DeploymentChanges(
    sides=[Side(files=[FileRead(path="deploy/values-production.yaml", status=FileStatus.MODIFIED,
                                patch=["+  model: v2"])])],
    lists_every_file=True
)
# What a step from an event's shape to the next one adds, where no release has
# shipped a step: an entry no event here is published with, so an event carrying
# it was brought up through the step and not read as it was stored.
AN_ENTRY_A_STEP_WROTE = DatedEntry(at=SOME_LOG_ENTRY.at,
                                   text="written by the step to the next shape")
# The shape a log read was stored in while its entries were lines of text, each
# opening with its time.
THE_SHAPE_OF_LINES = FIRST_SHAPE + 1
# A kind of event no release of this one publishes - as a newer release's
# would read to it.
SOME_KIND_NO_RELEASE_PUBLISHES = "some-kind-of-event-yet-to-come"
# Where a deploy opens: its pages, as they are held now, and its source as it was stored
# while they stood beside the repository.
SOME_PAGES = RevisionPages(repository_address="https://code.invalid/kuki/shop",
                           revision_address="https://code.invalid/kuki/shop/commit",
                           files_address="https://code.invalid/kuki/shop/files",
                           directory_address="https://code.invalid/kuki/shop/deploy")
SOME_REPOSITORY = "kuki/shop"
SOME_DIRECTORY = "deploy"
SOME_DEPLOY = ChangeEvent(
    kind=ChangeKind.DEPLOY, occurred_at=parse_iso("2026-08-30T09:58:00Z"),
    reference=SOME_REVISION, summary="some summary",
    revision_source=RevisionSource(repository=SOME_REPOSITORY, directory=SOME_DIRECTORY,
                                   pages=SOME_PAGES))
# A text a log read may be narrowed to: only the lines containing it.
SOME_TEXT_TO_NARROW_TO = "ZeroDivisionError"
# A change to who gets a flag, for the events that carry one.
SOME_WIDENING = AudienceChange(flag="some-flag", before="5% of users", after="everybody",
                               occurred_at=parse_iso("2026-09-22T09:15:00Z"),
                               made_by_argus=False)
# A request for the logs and the read that answered it, each asking for every
# line - and each narrowed to the lines containing `SOME_TEXT_TO_NARROW_TO`.
# Built as the module loads, since the cases below are parametrized by them.
A_REQUEST_FOR_EVERY_LINE = RetrievalRequested(incident_id=new_id(),
                                              channel=RetrievalChannel.LOGS,
                                              window_start=SOME_WINDOW_START,
                                              window_end=SOME_WINDOW_END)
A_READ_OF_EVERY_LINE = LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                                     window_end=SOME_WINDOW_END, entries=[SOME_LOG_ENTRY])
A_NARROWED_REQUEST = RetrievalRequested(incident_id=new_id(),
                                        channel=RetrievalChannel.LOGS,
                                        window_start=SOME_WINDOW_START,
                                        window_end=SOME_WINDOW_END,
                                        containing=SOME_TEXT_TO_NARROW_TO)
A_NARROWED_READ = LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                                window_end=SOME_WINDOW_END, entries=[SOME_LOG_ENTRY],
                                containing=SOME_TEXT_TO_NARROW_TO)


@pytest.mark.unit
def test_a_stored_event_is_read_back_as_the_event_that_was_published() -> None:
    Scenario() \
        .given(
            published := _some_logs_retrieved()
        ) \
        .when(lambda: parse_stored_event(published.kind, EVENT_SHAPES.current(published.kind),
                                         published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
def test_a_stored_event_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on: the row is at the shape
    # this release writes, which that release reads as one step behind.
    Scenario() \
        .given(
            published := _some_logs_retrieved(),
            one_step_on := _a_release_one_step_on(published.kind, _a_step_adding_an_entry)
        ) \
        .when(lambda: parse_stored_event(published.kind, EVENT_SHAPES.current(published.kind),
                                         published.model_dump(mode="json"), one_step_on)) \
        .then(it_carries([SOME_LOG_ENTRY, AN_ENTRY_A_STEP_WROTE]))


@pytest.mark.unit
@pytest.mark.parametrize("a_kind_a_narrowed_read_added_a_field_to", [RetrievalRequested,
                                                                     LogsRetrieved],
                         ids=["the-request", "the-read"])
def test_a_log_read_is_written_past_the_first_shape_of_its_kind(
        a_kind_a_narrowed_read_added_a_field_to: type[RetrievalRequested | LogsRetrieved]
) -> None:
    # Written in the first, a narrowed read would be read by an older release as
    # though it asked for every line, rather than waited for. Past it, not one on
    # from it: a field added later takes a step of its own.
    Scenario() \
        .given(
            kind := a_kind_a_narrowed_read_added_a_field_to.model_fields["kind"].default
        ) \
        .when(lambda: EVENT_SHAPES.current(kind)) \
        .then(_it_is_past_the_first_shape())


@pytest.mark.unit
def test_a_refusal_is_written_past_the_first_shape_of_its_kind() -> None:
    # It came to say that a record could not be read. A release that does not know those
    # values would pass over the line for good, rather than wait for one that does.
    Scenario() \
        .given(kind := ActionRefused.model_fields["kind"].default) \
        .when(lambda: EVENT_SHAPES.current(kind)) \
        .then(_it_is_past_the_first_shape())


@pytest.mark.unit
@pytest.mark.parametrize("shape", [FIRST_SHAPE, BEFORE_THE_METRICS_COULD_BE_UNREAD],
                         ids=["before-a-record-could-be", "before-the-metrics-could-be"])
def test_a_refusal_stored_before_a_reason_could_be_something_unread_is_read_as_it_stands(
    shape: int
) -> None:
    # Every reason it could give is one still. That there is a step at all is for the
    # reader of the release before, which cannot read the new ones.
    a_refusal = ActionRefused(incident_id=new_id(), hypothesis_id=None,
                              refusal=Refusal.NO_MITIGATION_PROPOSED,
                              candidate_number=None)

    Scenario() \
        .given(stored := a_refusal.model_dump(mode="json")) \
        .when(lambda: (shape < EVENT_SHAPES.current(a_refusal.kind),
                       parse_stored_event(a_refusal.kind, shape, stored))) \
        .then(the_answer_was((True, a_refusal)))


@pytest.mark.unit
def test_an_event_whose_kind_has_taken_no_step_is_written_in_the_first_shape() -> None:
    # Named all the same: a kind the shapes did not name could not be written.
    Scenario() \
        .given(a_kind_as_it_was_first_stored := PersonWrote.model_fields["kind"].default) \
        .when(lambda: EVENT_SHAPES.current(a_kind_as_it_was_first_stored)) \
        .then(the_answer_was(FIRST_SHAPE))


@pytest.mark.unit
@pytest.mark.parametrize(("published", "stored"), [
    (A_REQUEST_FOR_EVERY_LINE,
     A_REQUEST_FOR_EVERY_LINE.model_dump(mode="json", exclude={"containing"})),
    (A_READ_OF_EVERY_LINE,
     {**A_READ_OF_EVERY_LINE.model_dump(mode="json", exclude={"containing", "entries"}),
      "lines": [str(SOME_LOG_ENTRY)]})
], ids=["the-request", "the-read"])
def test_a_log_read_stored_before_one_could_be_narrowed_is_read_as_asking_for_every_line(
        published: RetrievalRequested | LogsRetrieved, stored: Stored) -> None:
    # Stored in the first shape, which had no `containing`: every read then
    # asked for every line, and is read back as having asked for them.
    Scenario() \
        .given(stored) \
        .when(lambda: parse_stored_event(published.kind, FIRST_SHAPE, stored)) \
        .then(all_of(_it_was_narrowed_to(None),
                     _it_is(published)))


@pytest.mark.unit
def test_a_log_read_stored_as_lines_is_read_as_its_entries() -> None:
    # Each line opened with its time, and one held the traceback under it: the time
    # is read once, here, and what is said of the entry is the line it was.
    some_lines = [
        "2026-08-30T10:03:00Z ERROR io-shop: checkout failed\nTraceback (most recent call last):"
        "\n  ZeroDivisionError: division by zero",
        "2026-08-30T10:04:00Z INFO io-shop: monthly-spend-feature=on",
        "2026-08-30T10:04:00Z ERROR io-shop: checkout failed"
    ]

    Scenario() \
        .given(stored := _a_log_read_stored_as(some_lines)) \
        .when(lambda: _the_log_read_stored_at(THE_SHAPE_OF_LINES, stored)) \
        .then(all_of(_its_entries_say(some_lines),
                     it_carries([
                         DatedEntry(at=datetime(2026, 8, 30, 10, 3, tzinfo=UTC),
                                    text="ERROR io-shop: checkout failed\n"
                                         "Traceback (most recent call last):\n"
                                         "  ZeroDivisionError: division by zero"),
                         DatedEntry(at=datetime(2026, 8, 30, 10, 4, tzinfo=UTC),
                                    text="INFO io-shop: monthly-spend-feature=on"),
                         DatedEntry(at=datetime(2026, 8, 30, 10, 4, tzinfo=UTC),
                                    text="ERROR io-shop: checkout failed")
                     ])))


@pytest.mark.unit
def test_the_read_tier_s_word_stored_among_the_lines_is_no_entry() -> None:
    # What the read tier said of a read was stored as the first of its lines. It is
    # not a thing the service logged, so it is in no account of what was.
    Scenario() \
        .given(
            stored := _a_log_read_stored_as([
                "WARN argus-read-mcp: log window clamped to 180 minutes",
                str(SOME_LOG_ENTRY)
            ])
        ) \
        .when(lambda: _the_log_read_stored_at(THE_SHAPE_OF_LINES, stored)) \
        .then(it_carries([SOME_LOG_ENTRY]))


@pytest.mark.unit
def test_a_stored_line_nothing_dates_joins_the_entry_above_or_is_left_out() -> None:
    # As the read tier has a line under an entry belong to it, and leaves out one
    # with no entry above it.
    some_line_under_it = "  ZeroDivisionError: division by zero"

    Scenario() \
        .given(
            stored := _a_log_read_stored_as([
                "a line nothing dates", str(SOME_LOG_ENTRY), some_line_under_it
            ])
        ) \
        .when(lambda: _the_log_read_stored_at(THE_SHAPE_OF_LINES, stored)) \
        .then(it_carries([
            DatedEntry(at=SOME_LOG_ENTRY.at, text=f"{SOME_LOG_ENTRY.text}\n{some_line_under_it}")
        ]))


@pytest.mark.unit
@pytest.mark.parametrize("lines", ["one line and not a list", [None]],
                         ids=["no-list", "a-line-that-is-no-text"])
def test_a_log_read_stored_as_anything_but_lines_of_text_is_refused_as_it_stands(
        lines: Stored) -> None:
    # Handed on by the step for the event to refuse, so a row nobody can read says
    # so as every other does rather than failing inside a step.
    Scenario() \
        .given(
            stored := {**_some_logs_retrieved().model_dump(mode="json", exclude={"entries"}),
                       "lines": lines}
        ) \
        .when(attempting(lambda: _the_log_read_stored_at(THE_SHAPE_OF_LINES, stored))) \
        .then(it_was_refused())


@pytest.mark.unit
@pytest.mark.parametrize("published", [A_NARROWED_REQUEST, A_NARROWED_READ],
                         ids=["the-request", "the-read"])
def test_a_narrowed_log_read_is_read_back_narrowed_to_the_text_it_asked_for(
        published: RetrievalRequested | LogsRetrieved) -> None:
    # The text kept, so the account says the read left lines out, and which.
    Scenario() \
        .given(published) \
        .when(lambda: parse_stored_event(published.kind, EVENT_SHAPES.current(published.kind),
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
        .given(the_shape_after_this_release_s := EVENT_SHAPES.current(published.kind) + 1) \
        .when(attempting(lambda: parse_stored_event(published.kind,
                                                    the_shape_after_this_release_s,
                                                    published.model_dump(mode="json")))) \
        .then(an_error_was_raised(NewerShape))


@pytest.mark.unit
def test_a_rollout_read_is_written_a_shape_on_for_each_thing_it_came_to_say() -> None:
    # That the platform has yet to look at the change, then how many replicas are
    # not available, then how many are replaced by ones alike, then that a deploy may be
    # from a repository with no pages, and then that a change can be to who gets a flag, a
    # kind either of its two deploys could be. A release that does not know one would say
    # what is not so - every replica on the new revision, or a restart as two revisions
    # serving: it waits for the release that does.
    what_it_came_to_say = ("is_awaiting_the_platform", "replicas_unavailable",
                           "replicas_replaced_alike", "pages", "flag-audience")

    Scenario() \
        .given(kind := RolloutRead.model_fields["kind"].default) \
        .when(lambda: EVENT_SHAPES.current(kind)) \
        .then(the_answer_was(FIRST_SHAPE + len(what_it_came_to_say)))


@pytest.mark.unit
@pytest.mark.parametrize("shape", [FIRST_SHAPE, FIRST_SHAPE + 1, FIRST_SHAPE + 2,
                                   FIRST_SHAPE + 3, FIRST_SHAPE + 4],
                         ids=["before-any", "before-the-unavailable", "before-the-replaced-alike",
                              "before-the-pages-were-apart", "before-who-gets-a-flag"])
def test_a_rollout_stored_in_an_earlier_shape_is_read_as_an_ordinary_one(shape: int) -> None:
    # The row as the first shape had it, which is how an ordinary one is still
    # written: nothing in it says the platform had yet to look, that a replica was
    # not available, or that one is replaced by one alike.
    looked_at = _a_rollout_read(awaiting_the_platform=False)
    in_the_first_shape: Stored = {
        "id": looked_at.id,
        "incident_id": looked_at.incident_id,
        "at": looked_at.model_dump(mode="json")["at"],
        "kind": looked_at.kind,
        "account": {
            "progress": {"replicas_wanted": SOME_FLEET_SIZE, "replicas_serving": SOME_FLEET_SIZE,
                         "replicas_updated": SOME_FLEET_SIZE, "is_paused": False,
                         "has_failed": False},
            "going_out": None,
            "before_it": None
        }
    }

    Scenario() \
        .given(in_the_first_shape) \
        .when(lambda: parse_stored_event(looked_at.kind, shape, in_the_first_shape)) \
        .then(_it_is(looked_at))


@pytest.mark.unit
@pytest.mark.parametrize(("published", "its_shape_then"), [
    (ChangesRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                      window_end=SOME_WINDOW_END, changes=[SOME_DEPLOY]), FIRST_SHAPE),
    (RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                 replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE),
        going_out=SOME_DEPLOY, before_it=SOME_DEPLOY)), FIRST_SHAPE + 3)
], ids=["the-changes", "the-rollout"])
def test_a_deploy_stored_with_its_pages_beside_its_repository_is_read_with_them_apart(
        published: ChangesRetrieved | RolloutRead, its_shape_then: int) -> None:
    # The last shape in which a deploy with no pages had no repository.
    Scenario() \
        .given(as_stored := _with_its_pages_beside_it(published.model_dump(mode="json"))) \
        .when(lambda: parse_stored_event(published.kind, its_shape_then, as_stored)) \
        .then(_it_is(published))


@pytest.mark.unit
@pytest.mark.parametrize(("awaiting_the_platform", "unavailable", "replaced_alike"),
                         [(True, 0, 0), (False, 1, 0), (False, 0, 1)],
                         ids=["awaiting-the-platform", "one-unavailable", "one-replaced-alike"])
def test_a_rollout_that_is_no_ordinary_one_is_read_back_as_it_was(
        unavailable: int, replaced_alike: int, *, awaiting_the_platform: bool) -> None:
    Scenario() \
        .given(published := _a_rollout_read(awaiting_the_platform=awaiting_the_platform,
                                            unavailable=unavailable,
                                            replaced_alike=replaced_alike)) \
        .when(lambda: parse_stored_event(published.kind, EVENT_SHAPES.current(published.kind),
                                         published.model_dump(mode="json"))) \
        .then(_it_is(published))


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
                entries=[SOME_LOG_ENTRY]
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
                      "  +  model: v2"],
                lists_every_file=False,
                comparison=DeploymentComparison.COMPARED,
                service=NOT_RECORDED,
                sides=NOT_RECORDED,
                deployed_at=None
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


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
        .when(lambda: parse_stored_event(
            "deployment-changes-read",
            EVENT_SHAPES.current("deployment-changes-read") - 1, stored)) \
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
        .then(it_was_refused())


@pytest.mark.unit
def test_a_verdict_read_back_is_the_answer_it_was_published_as() -> None:
    # Written as its own spelling and read back as the value, so what a reader
    # holds can be compared rather than recognised.
    Scenario() \
        .given(
            published := VerdictReached(incident_id=new_id(),
                                        hypothesis_id=None,
                                        outcome=Verdict.CONFIRMED,
                                        candidate_number=None,
                                        action_type=NOT_RECORDED,
                                        subject=NOT_RECORDED,
                                        performed=True)
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(all_of(_it_is(published), _its_verdict_is(Verdict.CONFIRMED)))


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
def test_a_recall_stored_before_a_rollback_said_its_revision_names_none() -> None:
    # What the walk was shown then: that the service was rolled back, and not from what.
    the_rollback = WhatWasTried(identity=ActionIdentity(action_type=ROLL_BACK_DEPLOYMENT,
                                                        subject="some-service"),
                                verdict=Verdict.REFUTED)
    published = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[RecalledIncident(incident_id=new_id(), tried=[the_rollback])])
    as_it_was_stored = published.model_dump(
        mode="json",
        exclude={"recalled": {"__all__": {"tried": {"__all__": {"took_away"}}}}}
    )

    Scenario() \
        .given(as_it_was_stored) \
        .when(lambda: parse_stored_event(published.kind, FIRST_SHAPE, as_it_was_stored)) \
        .then(the_answer_was(published))


@pytest.mark.unit
def test_a_recall_stored_before_a_revert_said_its_direction_says_none() -> None:
    # What the walk was shown then: that the flag was reverted, and not which way.
    the_revert = WhatWasTried(identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                                                      subject="some-flag"),
                              verdict=Verdict.REFUTED)
    published = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[RecalledIncident(incident_id=new_id(), tried=[the_revert])])
    as_it_was_stored = published.model_dump(
        mode="json",
        exclude={"recalled": {"__all__": {"tried": {"__all__": {"switched_on"}}}}}
    )

    Scenario() \
        .given(as_it_was_stored) \
        .when(lambda: parse_stored_event(published.kind, FIRST_SHAPE + 1, as_it_was_stored)) \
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
                refusal=Refusal.NOT_A_GENERIC_MITIGATION,
                candidate_number=None
            )
        ) \
        .when(lambda: parse_event(published.model_dump(mode="json"))) \
        .then(_it_is(published))


@pytest.mark.unit
@pytest.mark.parametrize("published", [
    FlagChangesRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                         window_end=SOME_WINDOW_END,
                         changes=[FlagChange(flag="some-flag", enabled=True,
                                             occurred_at=SOME_WIDENING.occurred_at),
                                  SOME_WIDENING]),
    ActionRefused(incident_id=new_id(), hypothesis_id=None,
                  refusal=Refusal.FLAG_AUDIENCE_CHANGED, audience=SOME_WIDENING,
                  candidate_number=None)
], ids=["read", "refused"])
def test_a_change_of_who_gets_a_flag_reads_back_as_one(published: IncidentEvent) -> None:
    # Beside a switch, and never as one: which way the flag went is what an action is
    # worked out from, and this went neither way.
    Scenario() \
        .given(published) \
        .when(lambda: parse_stored_event(published.kind, EVENT_SHAPES.current(published.kind),
                                         published.model_dump(mode="json"))) \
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
    some_move = CandidateSelected(incident_id=new_id(), hypothesis_id=new_id(),
                                  candidate_number=NOT_RECORDED)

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
        to_status=IncidentStatus.ESCALATED,
        reported=None
    ).model_dump(mode="json", exclude={"reported"})

    Scenario() \
        .given(stored_without_a_reporter) \
        .when(lambda: parse_stored_event("status-changed", FIRST_SHAPE,
                                         stored_without_a_reporter)) \
        .then(_nobody_reported_it())


@pytest.mark.unit
@pytest.mark.parametrize("nobody", [None, NOT_RECORDED], ids=["nobody", "not-recorded"])
def test_the_escalations_are_argus_s_own_moves_to_escalated_and_nothing_else(
        nobody: NotRecorded | None) -> None:
    # How an incident Argus could not end was handed over: its own move, said
    # once here for the page's head and the postmortem alike - two copies of the
    # rule are two answers to whether it escalated. A person's report never
    # moves an incident there, and one that did would not be Argus handing over.
    some_incident = new_id()

    Scenario() \
        .given(
            argus_s_move := StatusChanged(incident_id=some_incident,
                                          to_status=IncidentStatus.ESCALATED,
                                          reported=nobody),
            recorded := [
                StatusChanged(incident_id=some_incident,
                              to_status=IncidentStatus.INVESTIGATING,
                              reported=None),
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
        .then(it_reports(FixOutcome.NOT_WARRANTED))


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


def _a_rollout_read(*, awaiting_the_platform: bool, unavailable: int = 0,
                    replaced_alike: int = 0) -> RolloutRead:
    """Every replica counted as updated but those replaced by ones alike, whether or
    not the platform had looked at the latest change and however many were
    available."""
    return RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                 replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE - replaced_alike,
                                 replicas_unavailable=unavailable,
                                 is_awaiting_the_platform=awaiting_the_platform),
        going_out=None, before_it=None, replicas_replaced_alike=replaced_alike))


def _with_its_pages_beside_it(stored: Stored) -> Stored:
    """A dump as a release wrote it while a source's pages were fields of its own:
    wherever a source stands in it, its addresses beside its repository."""
    if isinstance(stored, list):
        return [_with_its_pages_beside_it(each) for each in stored]

    if not isinstance(stored, dict):
        return stored

    if isinstance(pages := stored.get("pages"), dict):
        return {**{name: value for name, value in stored.items() if name != "pages"}, **pages}

    return {name: _with_its_pages_beside_it(value) for name, value in stored.items()}


def _some_logs_retrieved() -> LogsRetrieved:
    return LogsRetrieved(incident_id=new_id(), window_start=SOME_WINDOW_START,
                         window_end=SOME_WINDOW_END, entries=[SOME_LOG_ENTRY])


def _a_step_adding_an_entry(raw: Stored) -> Stored:
    """Passes on anything it cannot add an entry to, as a shipped step does."""
    if not isinstance(raw, dict) or not isinstance(entries := raw["entries"], list):
        return raw

    return {**raw, "entries": [*entries, AN_ENTRY_A_STEP_WROTE.model_dump(mode="json")]}


def _a_log_read_stored_as(lines: list[str]) -> dict[str, Stored]:
    """A log read's row while its entries were stored as the lines they were."""
    return {**_some_logs_retrieved().model_dump(mode="json", exclude={"entries"}),
            "lines": [*lines]}


def _the_log_read_stored_at(shape: int, stored: Stored) -> LogsRetrieved:
    read_back = parse_stored_event(LogsRetrieved.model_fields["kind"].default, shape, stored)
    if not isinstance(read_back, LogsRetrieved):
        raise AssertionError(f"Expected a log read, got [{type(read_back).__name__}].")

    return read_back


def _a_release_one_step_on(kind: str, step: Upcaster) -> Shapes:
    """The shapes a release shipping `step` after every step this one ships
    would read with - so a row this release writes is one step behind there."""
    return Shapes(upcasters={**EVENT_SHAPES.upcasters,
                             kind: [*EVENT_SHAPES.steps_of(kind), step]})


def _its_entries_say(lines: list[str]) -> Assertion[LogsRetrieved]:
    def assertion(retrieved: LogsRetrieved) -> bool:
        said = [str(entry) for entry in retrieved.entries]
        if said != lines:
            raise AssertionError(f"Expected its entries said as {lines}, they are said as {said}.")

        return True

    return assertion


def _it_is_past_the_first_shape() -> Assertion[int]:
    def assertion(shape: int) -> bool:
        if shape <= FIRST_SHAPE:
            raise AssertionError(
                f"Expected the kind written past its first shape, {FIRST_SHAPE}, "
                f"it is written at {shape}."
            )

        return True

    return assertion


def _it_was_narrowed_to(expected: str | None) -> Assertion[object]:
    def assertion(read_back: object) -> bool:
        if not isinstance(read_back, RetrievalRequested | LogsRetrieved):
            raise AssertionError(f"Expected a log read, got [{type(read_back).__name__}].")

        if read_back.containing != expected:
            raise AssertionError(f"Expected the read narrowed to [{expected}], got "
                                 f"[{read_back.containing}].")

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
                                 lists_every_file=changes.lists_every_file,
                                 comparison=DeploymentComparison.COMPARED,
                                 service=NOT_RECORDED,
                                 deployed_at=None)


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
        if not isinstance(read_back, StatusChanged) or known(read_back.reported) is not None:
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
