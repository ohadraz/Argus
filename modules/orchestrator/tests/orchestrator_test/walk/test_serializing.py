"""How a walk's saved state is read back, whichever release saved it.

A type is saved under the module it was in, so one that has moved since is
saved under a module that is no longer there. The cases stand one there by
renaming the module inside what was saved - nothing else about a saved state
says which release wrote it - and read the state back as LangGraph does: each
field on its own, and the state built from all of them.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import fields, is_dataclass
from datetime import UTC, datetime
from enum import Enum

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import parse_iso
from core.models import AlarmClaim, Alert, IncidentStatus, Reference
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeKind,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    FlagChange,
    NoDiff,
    PodPlacement,
    RecordedPlacement,
    RevisionPages,
    RevisionSource,
    ServiceDependency,
    Side,
)
from investigation_contract import (
    Disproof,
    EstablishedOnset,
    Evidence,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
    MinutesSinceTheOnset,
    Reading,
    RetrievalChannel,
)
from mitigation_contract import (
    RESTART_SERVICE,
    Action,
    ActionIdentity,
    Attempt,
    DiscardCacheEntries,
    FlagUndo,
    PinAutoscaler,
    PinToAccelerator,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
)
from orchestrator.walk.serializing import the_types_a_walk_saves, the_walks_serializer
from orchestrator.walk.state import (
    ActionInFlight,
    CandidateCursor,
    Confirmed,
    Disproven,
    Ending,
    Escalated,
    IncidentState,
    NoMitigationForTheMode,
    NothingWorthTrying,
    Recommended,
    RoundEvidence,
    WhatWasLearnt,
)
from pydantic import BaseModel

SOME_INCIDENT_ID = "some-incident"
SOME_SERVICE = "some-service"
SOME_OTHER_SERVICE = "some-application"
SOME_FLAG = "some-flag"
SOME_OTHER_FLAG = "some-other-flag"
SOME_PATH = "src/some_module.py"
SOME_MOMENT = datetime(2026, 12, 23, 9, 30, tzinfo=UTC)
SOME_MINUTE = SOME_MOMENT.isoformat()

SOME_REVERT = RevertFeatureFlag(
    flag=SOME_FLAG,
    service=SOME_SERVICE,
    enabled=False,
    undo_descriptor=FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                             environment="some-environment", written_at=SOME_MOMENT)
)

# Every action a walk can hold, and every ending: one of each, so that a state
# holding them between them holds every type a walk can save.
EVERY_ACTION: Sequence[Action] = (
    SOME_REVERT,
    RollBackDeployment(service=SOME_OTHER_SERVICE),
    RestartService(service=SOME_SERVICE),
    ScaleOut(service=SOME_OTHER_SERVICE),
    PinAutoscaler(service=SOME_OTHER_SERVICE),
    PinToAccelerator(service=SOME_OTHER_SERVICE, accelerator="some-card"),
    DiscardCacheEntries(service=SOME_SERVICE, keys=("some-key", "another-key"))
)
EVERY_ENDING: Sequence[Ending] = (
    Disproven(disproof=Disproof(signals_judged=("some-signal",), earliest_minute=SOME_MOMENT,
                                latest_minute=SOME_MOMENT, minutes_judged=1)),
    NothingWorthTrying(),
    Confirmed(),
    Recommended(action=SOME_REVERT),
    NoMitigationForTheMode(somebody_elses_fault_for="some-hypothesis"),
    Escalated()
)

# Three of a walk's fields as a release that held each moment as text saved them, byte for
# byte: what it learnt, its onset and one read among it, a disproof that ended it, and a
# round's evidence, a flag's move and a deployment in it.
A_SAVED_KIND = "msgpack"
WHAT_WAS_LEARNT_AS_SAVED = (
    b"\xc8\x01\xa6\x05\x94\xb7orchestrator.walk.state\xadWhatWasLearnt\x88\xa8attempts\x90"
    b"\xacalready_read\x91\x84\xa7channel\xc76\x00\x93\xbeinvestigation_contract.reading"
    b"\xb0RetrievalChannel\xa4logs\xacwindow_start\xb42026-12-14T20:09:00Z"
    b"\xaawindow_end\xb42026-12-14T20:31:07Z\xaacontaining\xc0\xb2deployment_changes\x80"
    b"\xa5onset\x82\xa6minute\xb42026-12-14T20:24:00Z\xa9how_known\xc7;\x00\x93"
    b"\xbcinvestigation_contract.onset\xb3HowTheMinuteIsKnown\xa8measured\xa6rounds\x00"
    b"\xafattempts_handed\x00\xb1candidates_formed\x00\xb5unreachable_platforms\x90"
    b"\xb3model_validate_json"
)
A_DISPROOF_AS_SAVED = (
    b"\xc7\xc5\x05\x94\xb7orchestrator.walk.state\xa9Disproven\x82\xa4kind\xa9disproven"
    b"\xa8disproof\x84\xaesignals_judged\x91\xaaerror_rate"
    b"\xafearliest_minute\xb42026-12-14T17:24:00Z\xadlatest_minute\xb42026-12-14T20:24:00Z"
    b"\xaeminutes_judged\xcc\xb5\xb3model_validate_json"
)
A_ROUND_S_EVIDENCE_AS_SAVED = (
    b"\xc8\x01\xbf\x05\x94\xb7orchestrator.walk.state\xadRoundEvidence\x85\xacflag_changes"
    b"\x91\x85\xa4flag\xa9some-flag\xa7enabled\xc3\xaboccurred_at\xb42026-12-14T20:23:41Z"
    b"\xa5actor\xa5admin\xadmade_by_argus\xc2\xabdeployments\x91\x86\xa4kind\xc72\x00\x93"
    b"\xbeevidence_contract.change_event\xaaChangeKind\xa6deploy\xaboccurred_at\xb42026-12-"
    b"14T16:23:41Z\xa9reference\xa89f4c1e7b\xa7summary\xb1deployed 9f4c1e7b\xa5actor\xa4kuk"
    b"i\xafrevision_source\xc0\xa9placement\xc0\xacdependencies\x90\xb7minutes_since_the_on"
    b"set\xc7:\x00\x93\xbeinvestigation_contract.minutes\xb4MinutesSinceTheOnset\xa4read"
    b"\xb3model_validate_json"
)
# The same evidence as a release saved it while a read of the metrics had two answers, with
# yes for whether the readings cover the incident.
EVIDENCE_SAVED_WITH_TWO_ANSWERS = (
    b"\xc8\x01\x87\x05\x94\xb7orchestrator.walk.state\xadRoundEvidence\x85\xacflag_change"
    b"s\x91\x85\xa4flag\xa9some-flag\xa7enabled\xc3\xaboccurred_at\xb42026-12-14T20:23:41"
    b"Z\xa5actor\xa5admin\xadmade_by_argus\xc2\xabdeployments\x91\x86\xa4kind\xc72\x00"
    b"\x93\xbeevidence_contract.change_event\xaaChangeKind\xa6deploy\xaboccurred_at\xb420"
    b"26-12-14T16:23:41Z\xa9reference\xa89f4c1e7b\xa7summary\xb1deployed 9f4c1e7b\xa5acto"
    b"r\xa4kuki\xafrevision_source\xc0\xa9placement\xc0\xacdependencies\x90\xbbreadings_c"
    b"over_the_incident\xc3\xb3model_validate_json"
)
# A round's evidence as a release saved it while where a deployment opens was said beside
# its repository.
EVIDENCE_SAVED_WITH_ITS_PAGES_BESIDE_THE_REPOSITORY = (
    b"\xc8\x02\x1c\x05\x94\xb7orchestrator.walk.state\xadRoundEvidence\x85\xacflag_changes"
    b"\xc0\xabdeployments\x91\x86\xa4kind\xc72\x00\x93\xbeevidence_contract.change_event"
    b"\xaaChangeKind\xa6deploy\xaboccurred_at\xb42026-12-14T16:23:41Z\xa9reference"
    b"\xa89f4c1e7b\xa7summary\xb1deployed 9f4c1e7b\xa5actor\xa4kuki\xafrevision_source\x86"
    b"\xaarepository\xa9kuki/shop\xb2repository_address\xbehttps://code.invalid/kuki/shop"
    b"\xb0revision_address\xd9%https://code.invalid/kuki/shop/commit\xadfiles_address\xc0"
    b"\xa9directory\xa6deploy\xb1directory_address\xc0\xa9placement\xc0\xacdependencies"
    b"\x90\xb7minutes_since_the_onset\xc7:\x00\x93\xbeinvestigation_contract.minutes"
    b"\xb4MinutesSinceTheOnset\xa4read\xb3model_validate_json"
)
# How msgpack writes a yes and a no.
SAVED_YES = b"\xc3"
SAVED_NO = b"\xc2"


@pytest.mark.unit
@pytest.mark.parametrize("moved", [
    pytest.param(ChangeKind, id="what-kind-of-change"),
    pytest.param(DeploymentComparison, id="what-a-deployment-was-compared-with"),
    pytest.param(NoDiff, id="why-a-file-has-no-diff"),
    pytest.param(FailureMode, id="the-failure-mode"),
    pytest.param(HowTheMinuteIsKnown, id="how-the-minute-is-known"),
    pytest.param(RetrievalChannel, id="the-channel-read"),
    pytest.param(IncidentStatus, id="the-status"),
    pytest.param(AlarmClaim, id="what-the-alarm-claims")
])
def test_a_walk_saved_before_one_of_its_types_moved_comes_back_as_it_was(
    moved: type[Enum]
) -> None:
    # An enum is saved as its own type wherever it sits, and LangGraph reads one
    # whose module is gone as nothing at all - a hypothesis with a confidence and
    # no cause, which the state refuses.
    Scenario() \
        .given(a_walk := _a_walk_holding_everything()) \
        .when(lambda: _saved_and_read_back(a_walk, gone={moved.__module__})) \
        .then(_it_is_the_walk(a_walk))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "ending"), [
    *(pytest.param(action, EVERY_ENDING[0], id=action.action_type) for action in EVERY_ACTION),
    *(pytest.param(SOME_REVERT, ending, id=ending.kind) for ending in EVERY_ENDING)
])
def test_a_walk_saved_with_every_type_it_holds_elsewhere_comes_back_as_it_was(
    action: Action, ending: Ending
) -> None:
    # Whatever has moved since, all of it at once: each value comes back as the
    # plain one it was saved as, and the state makes each the type it is.
    Scenario() \
        .given(a_walk := _a_walk_holding_everything(action, ending)) \
        .when(lambda: _saved_and_read_back(
            a_walk, gone={module for module, _ in the_types_a_walk_saves()}
        )) \
        .then(_it_is_the_walk(a_walk))


@pytest.mark.unit
def test_a_walk_this_release_saved_comes_back_as_it_was() -> None:
    nothing_gone: set[str] = set()

    Scenario() \
        .given(a_walk := _a_walk_holding_everything()) \
        .when(lambda: _saved_and_read_back(a_walk, gone=nothing_gone)) \
        .then(_it_is_the_walk(a_walk))


@pytest.mark.unit
@pytest.mark.parametrize("saved", [
    pytest.param(WHAT_WAS_LEARNT_AS_SAVED, id="the-onset-and-a-reading"),
    pytest.param(A_DISPROOF_AS_SAVED, id="a-disproof"),
    pytest.param(A_ROUND_S_EVIDENCE_AS_SAVED, id="a-flag-s-move-and-a-deployment")
])
def test_a_walk_with_its_moments_saved_as_text_is_read_and_saved_again_the_same(
    saved: bytes
) -> None:
    # A walk outlives the release that began it, and its next step is saved beside the
    # ones before: a moment read as anything else, or written any other way, is a walk
    # that cannot be resumed.
    serializer = the_walks_serializer()

    Scenario() \
        .given(saved) \
        .when(lambda: serializer.dumps_typed(serializer.loads_typed((A_SAVED_KIND, saved)))) \
        .then(the_answer_was((A_SAVED_KIND, saved)))


@pytest.mark.unit
@pytest.mark.parametrize(("covered", "known"), [
    (SAVED_YES, MinutesSinceTheOnset.READ),
    (SAVED_NO, MinutesSinceTheOnset.NONE_PUBLISHED)
], ids=["read", "none-published"])
def test_a_walk_saved_while_a_read_had_two_answers_is_read_with_the_one_it_went_by(
    covered: bytes, known: MinutesSinceTheOnset
) -> None:
    # The old field is one this release does not have, and a name nobody reads is
    # dropped: a no would come back as the default, and the gate would leave to a person
    # an action the walk was about to take. What the round read beside it is kept.
    serializer = the_walks_serializer()
    saved = _saved_saying(EVIDENCE_SAVED_WITH_TWO_ANSWERS, "readings_cover_the_incident", covered)

    Scenario() \
        .given(saved) \
        .when(lambda: _a_walk_resumed_with(serializer.loads_typed((A_SAVED_KIND, saved)))) \
        .then(all_of(
            _it_knows_of_the_minutes(known),
            _it_kept_the_moves_of([SOME_FLAG]),
            _it_kept_the_deploys_of(["9f4c1e7b"])
        ))


@pytest.mark.unit
def test_a_walk_saved_with_its_pages_beside_the_repository_still_knows_the_repository(
) -> None:
    # What the walk goes by is where the code that ran is read. A page is opened from the
    # record's own events, never from here.
    serializer = the_walks_serializer()
    saved = EVIDENCE_SAVED_WITH_ITS_PAGES_BESIDE_THE_REPOSITORY

    Scenario() \
        .given(saved) \
        .when(lambda: _a_walk_resumed_with(serializer.loads_typed((A_SAVED_KIND, saved)))) \
        .then(all_of(
            _it_kept_the_deploys_of(["9f4c1e7b"]),
            _it_reads_the_deploys_in(["kuki/shop"])
        ))


@pytest.mark.unit
def test_the_types_a_walk_saves_are_every_model_and_enum_it_can_hold() -> None:
    # Held against states that between them hold everything: a type missing from
    # the list is read as a plain value with a warning, and one held by none of
    # these states is one the cases above say nothing of.
    Scenario() \
        .given(every_walk := [
            *(_a_walk_holding_everything(action=action) for action in EVERY_ACTION),
            *(_a_walk_holding_everything(ending=ending) for ending in EVERY_ENDING)
        ]) \
        .when(the_types_a_walk_saves) \
        .then(_they_are_the_types_of_everything_in(every_walk))


def _a_walk_holding_everything(action: Action = SOME_REVERT,
                               ending: Ending = EVERY_ENDING[0]) -> IncidentState:
    """A walk's state with every field holding something, and every value of
    each enum that has a place to hold them all."""
    return IncidentState(
        incident_id=SOME_INCIDENT_ID,
        alert=Alert(
            service=SOME_SERVICE,
            alert_name="some-alert",
            severity="some-severity",
            summary="some summary",
            started_at=SOME_MOMENT,
            stated_onset=SOME_MOMENT,
            claim=AlarmClaim.ITS_OWN_FINDING,
            stale_entry_keys=("some-key",),
            stale_entries_found=1,
            rule="some-rule",
            references=(Reference(source="some-source", kind="some-kind", value="some-value"),)
        ),
        status=IncidentStatus.MITIGATING,
        cursor=CandidateCursor(
            hypothesis=_a_hypothesis(FailureMode.FEATURE_FLAG_TOGGLE),
            candidates=[_a_hypothesis(mode) for mode in FailureMode],
            candidate_index=1
        ),
        evidence=_evidence_of_everything(),
        history=_everything_learnt(),
        action=ActionInFlight(proposed_action=action, acted_at=SOME_MOMENT,
                              action_because="some reason"),
        ending=ending,
        fix_found=True,
        steps=1
    )


def _saved_saying(saved: bytes, field: str, value: bytes) -> bytes:
    """What was saved, with the one byte after `field`'s name saying `value` instead."""
    where = saved.index(field.encode()) + len(field)

    return saved[:where] + value + saved[where + 1:]


def _a_walk_resumed_with(evidence: object) -> IncidentState:
    """The state LangGraph builds from what it read, with `evidence` for the round's."""
    return IncidentState.model_validate({
        **dict(_a_walk_holding_everything()), "evidence": evidence
    })


def _it_knows_of_the_minutes(expected: MinutesSinceTheOnset) -> Assertion[IncidentState]:
    def assertion(walk: IncidentState) -> bool:
        if walk.evidence.minutes_since_the_onset is not expected:
            raise AssertionError(
                f"Expected the walk to know of the incident's minutes [{expected}], and "
                f"it knows [{walk.evidence.minutes_since_the_onset}]."
            )

        return True

    return assertion


def _it_kept_the_moves_of(flags: Sequence[str]) -> Assertion[IncidentState]:
    def assertion(walk: IncidentState) -> bool:
        kept = [change.flag for change in walk.evidence.flag_changes or []]

        if kept != list(flags):
            raise AssertionError(f"Expected the moves of {flags} kept, got those of {kept}.")

        return True

    return assertion


def _it_kept_the_deploys_of(revisions: Sequence[str]) -> Assertion[IncidentState]:
    def assertion(walk: IncidentState) -> bool:
        kept = [deploy.reference for deploy in walk.evidence.deployments or []]

        if kept != list(revisions):
            raise AssertionError(
                f"Expected the deploys of {revisions} kept, got those of {kept}."
            )

        return True

    return assertion


def _it_reads_the_deploys_in(repositories: Sequence[str]) -> Assertion[IncidentState]:
    def assertion(walk: IncidentState) -> bool:
        known = [deploy.revision_source.repository if deploy.revision_source else None
                 for deploy in walk.evidence.deployments or []]

        if known != list(repositories):
            raise AssertionError(
                f"Expected the deploys to be read in {repositories}, got {known}."
            )

        return True

    return assertion


def _a_hypothesis(mode: FailureMode) -> Hypothesis:
    return Hypothesis(
        incident_id=SOME_INCIDENT_ID,
        summary="some summary",
        failure_mode=mode,
        confidence=0.5,
        supporting_evidence=[Evidence(claim="some claim", at=SOME_MOMENT)],
        subject=SOME_FLAG,
        from_state="OFF",
        to_state="ON",
        rank=1,
        number=1,
        faulting_service=SOME_SERVICE,
        tested=True,
        result="some result"
    )


def _evidence_of_everything() -> RoundEvidence:
    return RoundEvidence(
        flag_changes=[FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(SOME_MINUTE),
                                 actor="some-person", made_by_argus=False),
                      AudienceChange(flag=SOME_OTHER_FLAG, before="some audience",
                                     after="another audience",
                                     occurred_at=parse_iso(SOME_MINUTE),
                                     actor="some-person", made_by_argus=False)],
        deployments=[
            ChangeEvent(
                kind=kind,
                occurred_at=parse_iso(SOME_MINUTE),
                reference="some-revision",
                summary="some summary",
                actor="some-person",
                revision_source=RevisionSource(
                    repository="some/repository",
                    directory="some-directory",
                    pages=RevisionPages(
                        repository_address="https://some.host/some/repository",
                        revision_address="https://some.host/some/repository/some-revision",
                        files_address="https://some.host/some/repository/files",
                        directory_address="https://some.host/some/repository/some-directory"
                    )
                )
            ) for kind in ChangeKind
        ],
        placement=RecordedPlacement(
            onset=SOME_MOMENT,
            pods=(PodPlacement(pod="some-pod", node="some-node", accelerator="some-card",
                               started_at=SOME_MOMENT),),
            against_the_alarm=True
        ),
        dependencies=[ServiceDependency(name="some-dependency", purpose="some purpose",
                                        host="some-host", owner="some-team",
                                        ownership="internal")],
        minutes_since_the_onset=MinutesSinceTheOnset.NOT_READ
    )


def _everything_learnt() -> WhatWasLearnt:
    return WhatWasLearnt(
        attempts=[Attempt(
            identity=ActionIdentity(action_type=RESTART_SERVICE, subject=SOME_SERVICE),
            enabled=True,
            occurred_at=SOME_MINUTE,
            refuted_because="some reason"
        )],
        already_read=[Reading(channel, window_start=SOME_MOMENT, window_end=SOME_MOMENT,
                              containing="some text") for channel in RetrievalChannel],
        deployment_changes={
            comparison.value: DeploymentChanges(
                opening=["some opening line"],
                sides=[Side(sentence="some sentence", files=[
                    FileRead(path=SOME_PATH, status=FileStatus.MODIFIED, patch=["+some line"]),
                    FileRead(path=SOME_PATH, status=FileStatus.COPIED, no_diff=NoDiff.COPY,
                             copied_from="src/another_module.py"),
                    FileRead(path=SOME_PATH, status=FileStatus.ADDED, no_diff=NoDiff.NONE_CARRIED),
                    FileRead(path=SOME_PATH, status=FileStatus.RENAMED,
                             no_diff=NoDiff.MOVED, moved_from="src/another_module.py")
                ])],
                notices=["some notice"],
                lists_every_file=False,
                comparison=comparison,
                deployed_at=SOME_MOMENT
            ) for comparison in DeploymentComparison
        },
        onset=EstablishedOnset(minute=SOME_MOMENT,
                               how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT),
        rounds=1,
        attempts_handed=1,
        candidates_formed=1,
        unreachable_platforms=["cache", "flag-provider"]
    )


def _saved_and_read_back(walk: IncidentState, *, gone: Collection[str]) -> IncidentState:
    """The walk as a worker resuming it holds it, saved by a release that had
    each of the modules `gone` where this one has nothing.

    A field at a time and the state built from them, as LangGraph saves a graph's
    channels and hands a node its state. A module gone is its name struck out in
    what was saved, at the same length, since what is around it says how long it
    is."""
    serializer = the_walks_serializer()
    read: dict[str, object] = {}

    for field in IncidentState.model_fields:
        kind, saved = serializer.dumps_typed(getattr(walk, field))

        for module in gone:
            saved = saved.replace(module.encode(), b"x" * len(module))

        read[field] = serializer.loads_typed((kind, saved))

    return IncidentState.model_validate(read)


def _it_is_the_walk(expected: IncidentState) -> Assertion[IncidentState]:
    """That everything the walk held came back, each value of its own type.

    By how each is written as well as by its value: an enum's bare word equals
    the member it spells."""
    def assertion(read: IncidentState) -> bool:
        wrong = {
            field: (getattr(expected, field), getattr(read, field))
            for field in IncidentState.model_fields
            if getattr(read, field) != getattr(expected, field)
            or repr(getattr(read, field)) != repr(getattr(expected, field))
        }

        if wrong:
            raise AssertionError(f"Expected the walk back as it was saved, and these fields "
                                 f"differed (expected, got): {wrong}")

        return True

    return assertion


def _they_are_the_types_of_everything_in(
    walks: Sequence[IncidentState]
) -> Assertion[frozenset[tuple[str, str]]]:
    def assertion(listed: frozenset[tuple[str, str]]) -> bool:
        held = {(type(value).__module__, type(value).__name__)
                for walk in walks for value in _everything_in(walk)}

        if listed != held:
            raise AssertionError(f"Expected every type the walks hold listed and no other: "
                                 f"[{sorted(held - listed)}] held and not listed, "
                                 f"[{sorted(listed - held)}] listed and held by none.")

        return True

    return assertion


def _everything_in(value: object) -> Iterator[BaseModel | Enum]:
    """Every model and enum in `value`, itself among them, however deep."""
    if isinstance(value, BaseModel | Enum):
        yield value

    if isinstance(value, BaseModel):
        held: list[object] = [getattr(value, field) for field in type(value).model_fields]
    elif is_dataclass(value):
        held = [getattr(value, field.name) for field in fields(value)]
    elif isinstance(value, Mapping):
        held = list(value.values())
    elif isinstance(value, list | tuple):
        held = list(value)
    else:
        return

    for one in held:
        yield from _everything_in(one)
