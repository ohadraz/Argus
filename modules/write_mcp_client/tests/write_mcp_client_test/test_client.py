"""The write tier's client, over a session standing in for the tier.

How each call is asked, and what its caller is told of each way it can fail. The
five calls every kind of change shares take the kind's row, which the server
reads as well - so which tool each asks, and by which argument names, is written
out here and never read off that row: a name crossed in it would be wrong in
both alike. A further kind fails by name until its
tools are written here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final
from unittest.mock import create_autospec

import pytest
from argus_testkit import as_handed
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting
from core import Holding, RunLost, to_iso
from core.replay import Receipts
from mcp_transport import (
    Asking,
    CallRefused,
    LostAfterSending,
    McpClient,
    McpToolError,
    McpUnreachable,
    NothingSent,
    RefusedFor,
    WriteMcpEndpoint,
)
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    THE_CHANGE_KINDS,
    WRITE_TIER_CONTRACT,
    ActionKind,
    ChangeKind,
    ChangeRefusal,
    ChangeRefused,
    FlagUndo,
    Made,
    OnAFlag,
    OutcomeUnknown,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    PlatformChangeKind,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
    WriteTierUnreachable,
    a_change_made_since,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)
from pydantic import BaseModel
from write_mcp_client import WriteTier, write_mcp

from write_mcp_client_test.framework.changes import (
    SOME_CARD,
    SOME_FLAG,
    THE_ACCELERATOR_PIN_PLANNED,
    THE_AUTOSCALER_PIN_PLANNED,
    THE_FLAG_CHANGE_PLANNED,
    THE_FLAG_OFF,
    THE_PLATFORM_S_TIME,
    THE_PROVIDER_S_TIME,
    THE_ROLLBACK_PLANNED,
    THE_SCALE_OUT_PLANNED,
    THE_SERVICE,
    THE_SERVICE_ON_SOME_CARD,
    WHOSE_FLAG_IT_IS,
)
from write_mcp_client_test.framework.changes import (
    SOME_SERVICE as SOME_OTHER_SERVICE,
)

SINCE = datetime(2026, 8, 20, 11, tzinfo=UTC)


# A plan and a descriptor nothing in a case reads, for the cases about how a
# write is asked rather than what it writes.
DONT_CARE_PLANNED_FLAG = Planned(descriptor=FlagUndo(flag=SOME_FLAG, was_enabled=True),
                                 since=THE_PROVIDER_S_TIME)


DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_CACHE_KEY = "dont-care:cache:key"
DONT_CARE_BRANCH = "argus/dont-care"
DONT_CARE_BASE = "main"
DONT_CARE_TEXT = "dont care"

# A wait that is not the one a process defaults to - so a client built waiting it
# waits as long as it was told, and not for a figure of its own.
SOME_ANSWER_BOUND = 690.0
DONT_CARE_ANSWER_BOUND = 1.0
DONT_CARE_HOST = "dont-care-host"
DONT_CARE_PORT = 8199
DONT_CARE_ENDPOINT = as_handed(WriteMcpEndpoint)(
    write_mcp_host=DONT_CARE_HOST,
    write_mcp_port=DONT_CARE_PORT
)


# The two writes a second asking would make twice: neither leaves a mark a
# second asking could find. A restart is Argo CD's own resource action, and a
# discard removes what it names.
EVERY_WRITE_NOT_TO_BE_ASKED_TWICE = [
    pytest.param(lambda tier: tier.restart_service(DONT_CARE_SERVICE),
                 id="restart"),
    pytest.param(lambda tier: tier.discard_cache_entries(DONT_CARE_SERVICE, [DONT_CARE_CACHE_KEY]),
                 id="discard")
]


# Every other write: each finds its own mark at its target, or what it wrote,
# and answers a second asking as made.
EVERY_WRITE_ASKED_AGAIN_AS_MADE = [
    pytest.param(lambda tier: tier.make(FLAG_CHANGES, DONT_CARE_PLANNED_FLAG),
                 id="flag"),
    pytest.param(lambda tier: tier.make(
        ROLLBACKS, Planned(descriptor=THE_ROLLBACK_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="rollback"),
    pytest.param(lambda tier: tier.put_back(ROLLBACKS, THE_ROLLBACK_PLANNED),
                 id="rollback-put-back"),
    pytest.param(lambda tier: tier.make(
        SCALE_OUTS, Planned(descriptor=THE_SCALE_OUT_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="scale-out"),
    pytest.param(lambda tier: tier.put_back(SCALE_OUTS, THE_SCALE_OUT_PLANNED),
                 id="scale-out-put-back"),
    pytest.param(lambda tier: tier.make(
        AUTOSCALER_PINS, Planned(descriptor=THE_AUTOSCALER_PIN_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="autoscaler-pin"),
    pytest.param(lambda tier: tier.put_back(AUTOSCALER_PINS, THE_AUTOSCALER_PIN_PLANNED),
                 id="autoscaler-pin-put-back"),
    pytest.param(lambda tier: tier.make(
        ACCELERATOR_PINS,
        Planned(descriptor=THE_ACCELERATOR_PIN_PLANNED, since=THE_PLATFORM_S_TIME)),
                 id="accelerator-pin"),
    pytest.param(lambda tier: tier.put_back(ACCELERATOR_PINS, THE_ACCELERATOR_PIN_PLANNED),
                 id="accelerator-pin-put-back"),
    pytest.param(lambda tier: tier.commit_to_new_branch(
        DONT_CARE_BRANCH, DONT_CARE_BASE, {DONT_CARE_TEXT: DONT_CARE_TEXT}, DONT_CARE_TEXT,
        service=DONT_CARE_SERVICE),
                 id="branch"),
    pytest.param(lambda tier: tier.open_pull_request(
        DONT_CARE_BRANCH, DONT_CARE_BASE, DONT_CARE_TEXT, DONT_CARE_TEXT,
        service=DONT_CARE_SERVICE),
                 id="pull-request")
]


# Every read the write tier serves: the plans, whether a claim's change was
# made, whether a change made is still Argus's, and the flag provider's log.
DONT_CARE_PLANNED_ROLLBACK = Planned(descriptor=THE_ROLLBACK_PLANNED, since=THE_PLATFORM_S_TIME)
DONT_CARE_PLANNED_SCALE_OUT = Planned(descriptor=THE_SCALE_OUT_PLANNED,
                                      since=THE_PLATFORM_S_TIME)


DONT_CARE_PLANNED_AUTOSCALER_PIN = Planned(descriptor=THE_AUTOSCALER_PIN_PLANNED,
                                           since=THE_PLATFORM_S_TIME)


DONT_CARE_PLANNED_ACCELERATOR_PIN = Planned(descriptor=THE_ACCELERATOR_PIN_PLANNED,
                                            since=THE_PLATFORM_S_TIME)


EVERY_READ_OF_THE_WRITE_TIER = [
    pytest.param(lambda tier: tier.plan(
        FLAG_CHANGES, OnAFlag(flag=SOME_FLAG, enabled=False)), id="plan-flag"),
    pytest.param(lambda tier: tier.plan(ROLLBACKS, THE_SERVICE),
                 id="plan-rollback"),
    pytest.param(lambda tier: tier.plan(SCALE_OUTS, THE_SERVICE),
                 id="plan-scale-out"),
    pytest.param(lambda tier: tier.plan(AUTOSCALER_PINS, THE_SERVICE),
                 id="plan-autoscaler-pin"),
    pytest.param(lambda tier: tier.plan(ACCELERATOR_PINS, THE_SERVICE_ON_SOME_CARD),
                 id="plan-accelerator-pin"),
    pytest.param(lambda tier: tier.was_made(FLAG_CHANGES, DONT_CARE_PLANNED_FLAG),
                 id="whether-flag-was-made"),
    pytest.param(lambda tier: tier.was_made(ROLLBACKS, DONT_CARE_PLANNED_ROLLBACK),
                 id="whether-rollback-was-made"),
    pytest.param(lambda tier: tier.was_made(SCALE_OUTS, DONT_CARE_PLANNED_SCALE_OUT),
                 id="whether-scale-out-was-made"),
    pytest.param(lambda tier: tier.was_made(AUTOSCALER_PINS, DONT_CARE_PLANNED_AUTOSCALER_PIN),
                 id="whether-autoscaler-pin-was-made"),
    pytest.param(lambda tier: tier.was_made(ACCELERATOR_PINS, DONT_CARE_PLANNED_ACCELERATOR_PIN),
                 id="whether-accelerator-pin-was-made"),
    pytest.param(lambda tier: tier.flag_still_argus_s(
        DONT_CARE_PLANNED_FLAG, DONT_CARE_PLANNED_FLAG.descriptor),
                 id="flag-still-argus-s"),
    pytest.param(lambda tier: tier.still_argus_s(ROLLBACKS, THE_ROLLBACK_PLANNED),
                 id="rollback-still-argus-s"),
    pytest.param(lambda tier: tier.still_argus_s(SCALE_OUTS, THE_SCALE_OUT_PLANNED),
                 id="scale-out-still-argus-s"),
    pytest.param(lambda tier: tier.still_argus_s(AUTOSCALER_PINS, THE_AUTOSCALER_PIN_PLANNED),
                 id="autoscaler-pin-still-argus-s"),
    pytest.param(lambda tier: tier.still_argus_s(ACCELERATOR_PINS, THE_ACCELERATOR_PIN_PLANNED),
                 id="accelerator-pin-still-argus-s"),
    pytest.param(lambda tier: tier.get_recent_flag_changes(WHOSE_FLAG_IT_IS, SINCE),
                 id="recent-flag-changes"),
    pytest.param(lambda tier: tier.was_flag_changed_by_others_since(
        WHOSE_FLAG_IT_IS, SOME_FLAG, THE_PROVIDER_S_TIME), id="flag-changed-by-others")
]


# Every call the tier has, whatever it asks: each is said to its caller in the
# domain's words, never the wire's.
EVERY_CALL_OF_THE_WRITE_TIER = [
    *EVERY_WRITE_NOT_TO_BE_ASKED_TWICE,
    *EVERY_WRITE_ASKED_AGAIN_AS_MADE,
    *EVERY_READ_OF_THE_WRITE_TIER
]


@dataclass(frozen=True, kw_only=True)
class _Written:
    """What one kind's row has the tier asked.

    `tools` is by the question each answers, which is the client's name for the
    call that asks it. `asked_with` is `asked` by the names the plan's tool has
    for it, and `beside_the_plan` what the write is asked with besides the plan
    itself, for the change `undo` puts back.
    """

    asked: BaseModel
    asked_with: dict[str, object]
    undo: UndoDescriptor
    beside_the_plan: dict[str, object]
    tools: dict[str, str]


WRITTEN_HERE: Final[Mapping[type[ActionKind], _Written]] = {
    RevertFeatureFlag: _Written(
        asked=THE_FLAG_OFF,
        asked_with={"flag": SOME_FLAG, "service": WHOSE_FLAG_IT_IS, "enabled": False},
        undo=THE_FLAG_CHANGE_PLANNED,
        beside_the_plan={"enabled": False},
        tools={
            "plan": "plan_flag",
            "make": "set_feature_flag",
            "was_made": "whether_flag_was_made"
        }
    ),
    RollBackDeployment: _Written(
        asked=THE_SERVICE,
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=THE_ROLLBACK_PLANNED,
        beside_the_plan={},
        tools={
            "plan": "plan_rollback",
            "make": "roll_back_deployment",
            "was_made": "whether_rollback_was_made",
            "still_argus_s": "rollback_still_argus_s",
            "put_back": "restore_deployment"
        }
    ),
    ScaleOut: _Written(
        asked=THE_SERVICE,
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=THE_SCALE_OUT_PLANNED,
        beside_the_plan={},
        tools={
            "plan": "plan_scale_out",
            "make": "scale_out",
            "was_made": "whether_scale_out_was_made",
            "still_argus_s": "scale_out_still_argus_s",
            "put_back": "restore_replica_count"
        }
    ),
    PinAutoscaler: _Written(
        asked=THE_SERVICE,
        asked_with={"application": SOME_OTHER_SERVICE},
        undo=THE_AUTOSCALER_PIN_PLANNED,
        beside_the_plan={},
        tools={
            "plan": "plan_autoscaler_pin",
            "make": "pin_autoscaler",
            "was_made": "whether_autoscaler_pin_was_made",
            "still_argus_s": "autoscaler_pin_still_argus_s",
            "put_back": "restore_autoscaler_floor"
        }
    ),
    PinToAccelerator: _Written(
        asked=THE_SERVICE_ON_SOME_CARD,
        asked_with={"application": SOME_OTHER_SERVICE, "accelerator": SOME_CARD},
        undo=THE_ACCELERATOR_PIN_PLANNED,
        beside_the_plan={},
        tools={
            "plan": "plan_accelerator_pin",
            "make": "pin_to_accelerator",
            "was_made": "whether_accelerator_pin_was_made",
            "still_argus_s": "accelerator_pin_still_argus_s",
            "put_back": "restore_accelerator_pin"
        }
    )
}


# Each question with what kind of call it is, over every kind it is asked of. A
# flag is asked after with its plan beside its record, and put back by a change
# of its own, so the last two are the platform's kinds' alone.
EVERY_QUESTION_OF_A_KIND = [
    pytest.param(its, question, asking, id=f"{question}-{its.action.__name__}")
    for question, asking, of_the_platform_alone in (
        ("plan", Asking.READ, False),
        ("make", Asking.CHANGE, False),
        ("was_made", Asking.READ, False),
        ("still_argus_s", Asking.READ, True),
        ("put_back", Asking.CHANGE, True)
    )
    for its in THE_CHANGE_KINDS
    if isinstance(its, PlatformChangeKind) or not of_the_platform_alone
]


# What a fix is committed with and proposed as: no two alike, so one handed on as
# another shows.
SOME_FIX_BRANCH = "argus/guard-the-monthly-spend"
SOME_SERVICE = "payments"
SOME_COMMIT = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"
SOME_FILES = {"io_shop/spend.py": "MONTHLY_SPEND = 0\n"}
SOME_MESSAGE = "Guard the monthly spend"
SOME_BASE_BRANCH = "main"
SOME_TITLE = "Guard the monthly spend against an empty month"
SOME_BODY = "The spend is divided by a count that can be zero."

# Each call that belongs to no kind and whose answer no case here reads: the tool
# it asks and what it asks it with. Whether anybody changed a flag is asked in a
# case of its own, beside what is answered.
EVERY_CALL_OF_NO_KIND = [
    pytest.param(lambda tier: tier.discard_cache_entries(DONT_CARE_SERVICE, [DONT_CARE_CACHE_KEY]),
                 "discard_cache_entries", Asking.CHANGE_ASKED_ONCE,
                 {"service": DONT_CARE_SERVICE, "keys": [DONT_CARE_CACHE_KEY]},
                 id="discard"),
    pytest.param(lambda tier: tier.restart_service(DONT_CARE_SERVICE),
                 "restart_service", Asking.CHANGE_ASKED_ONCE,
                 {"service": DONT_CARE_SERVICE},
                 id="restart"),
    pytest.param(lambda tier: tier.get_recent_flag_changes(WHOSE_FLAG_IT_IS, SINCE),
                 "get_recent_flag_changes", Asking.READ,
                 {"service": WHOSE_FLAG_IT_IS, "since": to_iso(SINCE)},
                 id="recent-flag-changes"),
    pytest.param(lambda tier: tier.commit_to_new_branch(
        SOME_FIX_BRANCH, SOME_COMMIT, SOME_FILES, SOME_MESSAGE, service=SOME_SERVICE),
                 "commit_to_new_branch", Asking.CHANGE,
                 {"service": SOME_SERVICE, "branch": SOME_FIX_BRANCH,
                  "base_commit": SOME_COMMIT, "files": SOME_FILES, "message": SOME_MESSAGE},
                 id="branch"),
    pytest.param(lambda tier: tier.open_pull_request(
        SOME_FIX_BRANCH, SOME_BASE_BRANCH, SOME_TITLE, SOME_BODY, service=SOME_SERVICE),
                 "open_pull_request", Asking.CHANGE,
                 {"service": SOME_SERVICE, "head_branch": SOME_FIX_BRANCH,
                  "base_branch": SOME_BASE_BRANCH, "title": SOME_TITLE, "body": SOME_BODY},
                 id="pull-request")
]


# A refusal saying everything a refusal can - which it was, what it left, and
# that the change had landed - so a translation that dropped any of it shows.
SOMEBODY_S_CHANGE_SINCE = a_change_made_since("somebody scaled it since the plan",
                                              THE_SCALE_OUT_PLANNED, performed=True)

# One refusal of every kind this client is ever told of. A lost run is the one it is
# not: the transport raises that as `RunLost`, before anything it carried is read.
EVERY_REFUSAL_A_CALL_IS_ANSWERED_WITH = [
    pytest.param(refusal, id=str(refusal.kind)) for refusal in (
        SOMEBODY_S_CHANGE_SINCE,
        an_exhausted_action("it is as large as it may be made"),
        an_unreachable_platform("some-deployment-platform", "stopped answering",
                                THE_SCALE_OUT_PLANNED),
        a_refusal_saying_what_it_left("the platform said no", THE_SCALE_OUT_PLANNED),
        with_what_it_left("the answer was lost", THE_SCALE_OUT_PLANNED)
    )
]

# What the transport said of a tool that failed without a refusal, and of a
# change sent and never answered.
SOME_FAILURE = "[scale_out] failed: the platform's answer could not be read"
SOME_OUTAGE = "no session to the write tier"
SOME_LOSS = "[restart_service] was sent and no answer came back"

# The two failures that are not the tier's answer, and reach the caller of a change as
# they came: a walk whose run is another claim's, and a client closed with the change in
# flight, which may have been sent.
EVERY_FAILURE_THAT_IS_NOT_THE_TIER_S_ANSWER = [
    pytest.param(lambda: RunLost("a newer claim holds the run"), id="lost-run"),
    pytest.param(lambda: McpUnreachable("the client closed while it was in flight"),
                 id="closed-in-flight")
]


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_WRITE_NOT_TO_BE_ASKED_TWICE)
def test_a_write_a_second_asking_would_make_twice_is_asked_not_to_be_asked_again(
    asking: Callable[[WriteTier], object]
) -> None:
    # The transport asks a call once more over a new session where the first
    # got no answer. For a restart, that is a second restart: so this write
    # says it is not to be asked again, and a lost answer reaches the walk as
    # lost rather than as a service restarted twice.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.CHANGE_ASKED_ONCE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_WRITE_ASKED_AGAIN_AS_MADE)
def test_a_write_a_second_asking_answers_as_made_is_left_to_be_asked_again(
    asking: Callable[[WriteTier], object]
) -> None:
    # The other half: a write whose second asking finds what the first made is
    # how a lost answer is recovered, and marking it not to be asked again
    # would hand an incident to a person over a change that is known.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.CHANGE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_READ_OF_THE_WRITE_TIER)
def test_a_read_of_the_write_tier_is_asked_as_a_read(
    asking: Callable[[WriteTier], object]
) -> None:
    # A plan, whether a claim's change was made, whether a change is still
    # Argus's: none changes anything, so a lost answer is no change nobody can
    # account for - asked again, and failing as that asking failed.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_asked(session, kind=Asking.READ)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("its", "question", "asking"), EVERY_QUESTION_OF_A_KIND)
def test_each_question_of_a_kind_is_asked_of_that_kind_s_tool(
    its: ChangeKind[Any, Any], question: str, asking: Asking
) -> None:
    # Crossed, a question would be asked of another tool: a claim nobody made
    # answered as still standing, or a put-back asked as a read, whose lost
    # answer is then no change nobody can account for.
    written = _written_for(its)

    Scenario() \
        .given(
            session := _a_session_answering(written.undo)
        ) \
        .when(
            lambda: getattr(WriteTier(session), question)(its, _handed(written, question))
        ) \
        .then(
            _the_tier_was_asked(session, written.tools[question], asking,
                                _its_arguments(written, question))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("calling_it", "tool", "asking", "arguments"), EVERY_CALL_OF_NO_KIND)
def test_each_call_of_no_kind_is_asked_of_the_tool_of_its_own_name(
    calling_it: Callable[[WriteTier], object], tool: str, asking: Asking,
    arguments: dict[str, object]
) -> None:
    # No row says these names, so nothing but this holds the client's spelling of
    # them: a tool misspelt is one the tier does not serve, found out in an
    # incident.
    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            lambda: calling_it(WriteTier(session))
        ) \
        .then(
            _the_tier_was_asked(session, tool, asking, arguments)
        )


@pytest.mark.unit
def test_whether_a_flag_is_still_argus_s_is_asked_with_the_plan_beside_the_record() -> None:
    # The provider's history is read from the plan's own read, so the record
    # alone would not say from when.
    the_flag_changed = FlagUndo(flag=SOME_FLAG, was_enabled=True, written_at=THE_PROVIDER_S_TIME)

    Scenario() \
        .given(
            session := _a_session_answering_anything()
        ) \
        .when(
            lambda: WriteTier(session).flag_still_argus_s(DONT_CARE_PLANNED_FLAG,
                                                          the_flag_changed)
        ) \
        .then(
            _the_tier_was_asked(session, "flag_still_argus_s", Asking.READ, {
                "planned": DONT_CARE_PLANNED_FLAG.model_dump(mode="json"),
                "descriptor": the_flag_changed.model_dump(mode="json")
            })
        )


@pytest.mark.unit
@pytest.mark.parametrize("answer", [True, False, None],
                         ids=["yes", "no", "nobody can say"])
def test_what_the_tier_answers_about_who_changed_a_flag_is_the_answer(
    *, answer: bool | None
) -> None:
    # The provider's adapter decides each, from who the provider says made each
    # change; this side reads the answer and adds nothing - least of all a
    # `False` where the tier said nobody can say. A read that failed is not
    # answered here: it raises, and the flag's kind says what that comes to.
    Scenario() \
        .given(
            session := _a_session_read_as_answering(answer)
        ) \
        .when(
            lambda: WriteTier(session).was_flag_changed_by_others_since(
                WHOSE_FLAG_IT_IS, SOME_FLAG, THE_PROVIDER_S_TIME
            )
        ) \
        .then(all_of(
            the_answer_was(answer),
            _the_tier_was_asked(session, "was_flag_changed_by_others_since", Asking.READ,
                                {"service": WHOSE_FLAG_IT_IS, "flag": SOME_FLAG,
                                 "since": to_iso(THE_PROVIDER_S_TIME)})
        ))


@pytest.mark.unit
@pytest.mark.parametrize("question", ["plan", "make", "was_made"])
@pytest.mark.parametrize("its", THE_CHANGE_KINDS, ids=lambda its: its.action.__name__)
def test_a_write_answered_with_another_kind_s_record_is_refused(
    its: ChangeKind[Any, Any], question: str
) -> None:
    # A change planned or recorded as one nobody made is one nobody could put
    # back, so it is refused as it arrives, naming what was answered.
    written = _written_for(its)
    another_kind_s = next(other.undo for action, other in WRITTEN_HERE.items()
                          if action is not its.action)

    Scenario() \
        .given(
            session := _a_session_read_as_answering(_answered(another_kind_s, question))
        ) \
        .when(
            attempting(lambda: getattr(WriteTier(session), question)(
                its, _handed(written, question)))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            *(the_error_mentioned(named)
              for named in _what_the_refusal_names(written, another_kind_s, question))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_refusal_the_tier_answered_with_reaches_the_caller_as_the_refusal_it_gave(
    asking: Callable[[WriteTier], object]
) -> None:
    # The Mitigator and the walk decide on which refusal it was and what it
    # left, never on how it travelled - so what reaches them is the refusal the
    # tool raised, whole, as the domain's own exception.
    Scenario() \
        .given(
            session := _a_session_raising(_a_call_refused(
                SOMEBODY_S_CHANGE_SINCE.words,
                carrying=SOMEBODY_S_CHANGE_SINCE.model_dump(mode="json")
            ))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_refused_with(SOMEBODY_S_CHANGE_SINCE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("refusal", EVERY_REFUSAL_A_CALL_IS_ANSWERED_WITH)
def test_a_refusal_of_any_kind_reaches_the_caller_whole(refusal: ChangeRefusal) -> None:
    Scenario() \
        .given(
            session := _a_session_raising(
                _a_call_refused(refusal.words, carrying=refusal.model_dump(mode="json"))
            )
        ) \
        .when(
            attempting(lambda: WriteTier(session).restart_service(DONT_CARE_SERVICE))
        ) \
        .then(
            _it_was_refused_with(refusal)
        )


@pytest.mark.unit
def test_a_refusal_that_carried_nothing_reaches_the_caller_vouching_for_nothing(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            session := _a_session_raising(_a_call_refused(SOME_FAILURE, carrying=None))
        ) \
        .when(
            attempting(lambda: WriteTier(session).restart_service(DONT_CARE_SERVICE))
        ) \
        .then(all_of(
            _it_was_refused_with(with_what_it_left(SOME_FAILURE, None)),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
def test_a_carried_refusal_nobody_here_can_read_vouches_for_nothing_and_is_logged(
    caplog: pytest.LogCaptureFixture
) -> None:
    # What it said of the estate is lost, and read as "it left nothing" it would close
    # an incident over a change still there.
    Scenario() \
        .given(
            session := _a_session_raising(
                _a_call_refused(SOME_FAILURE, carrying={"kind": "a-kind-nobody-has"})
            )
        ) \
        .when(
            attempting(lambda: WriteTier(session).restart_service(DONT_CARE_SERVICE))
        ) \
        .then(all_of(
            _it_was_refused_with(with_what_it_left(SOME_FAILURE, None)),
            one_record_was_logged(caplog, "write_mcp_client.client", logging.WARNING,
                                  "what a refusal carried could not be read",
                                  values={"tool": "restart_service"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_tool_that_failed_without_a_refusal_reaches_the_caller_vouching_for_nothing(
    asking: Callable[[WriteTier], object]
) -> None:
    # A tool that raised for a reason nobody foresaw said nothing about the
    # estate. It is a refusal all the same, in its own words - but one that
    # cannot vouch for what it left, since a failure nobody accounted for is
    # not one that changed nothing.
    Scenario() \
        .given(
            session := _a_session_raising(McpToolError(SOME_FAILURE))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_refused_with(with_what_it_left(SOME_FAILURE, None))
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_call_sent_and_never_answered_reaches_the_caller_as_an_outcome_nobody_knows(
    asking: Callable[[WriteTier], object]
) -> None:
    # Neither a refusal - nothing answered - nor a tier nobody reached: the
    # change may have been made, and the walk records the claim as nobody can
    # say, in the transport's words.
    Scenario() \
        .given(
            session := _a_session_raising(LostAfterSending(SOME_LOSS))
        ) \
        .when(
            attempting(lambda: asking(WriteTier(session)))
        ) \
        .then(
            _it_was_unknown_saying(SOME_LOSS)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_CALL_OF_THE_WRITE_TIER)
def test_a_tier_that_was_not_there_is_said_to_be_that_whatever_was_asked(
    asking: Callable[[WriteTier], object]
) -> None:
    # Argus's own server, replaced by a new version of it: nothing was asked, so what had
    # yet to begin can be tried again.
    with pytest.raises(WriteTierUnreachable, match=SOME_OUTAGE):
        asking(WriteTier(_a_session_raising(NothingSent(SOME_OUTAGE))))


@pytest.mark.unit
def test_a_tier_no_session_can_be_had_with_is_said_not_to_be_there() -> None:
    session = create_autospec(McpClient, instance=True)
    session.what_it_was_told.side_effect = McpUnreachable(SOME_OUTAGE)

    with pytest.raises(WriteTierUnreachable, match=SOME_OUTAGE):
        WriteTier(session).is_there()


@pytest.mark.unit
def test_a_tier_that_answers_is_there_and_is_asked_nothing_of_the_estate() -> None:
    # A tool called to find out would be a change made, or a read of a platform that may
    # itself be away.
    session = create_autospec(McpClient, instance=True)
    session.what_it_was_told.return_value = {}

    Scenario() \
        .given(session) \
        .when(attempting(lambda: WriteTier(session).is_there())) \
        .then(all_of(
            the_answer_was(None),
            _no_tool_was_called(session)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_failure", EVERY_FAILURE_THAT_IS_NOT_THE_TIER_S_ANSWER)
def test_a_failure_that_is_not_the_tier_s_answer_reaches_the_caller_as_it_came(
    a_failure: Callable[[], BaseException]
) -> None:
    # A lost run stops the walk, and a tier nobody reached passes over every
    # action: neither is a refusal, and read as one the walk would try the next
    # candidate on a run that is not its own, or on a tier that is not there.
    failure = a_failure()

    Scenario() \
        .given(
            session := _a_session_raising(failure)
        ) \
        .when(
            attempting(lambda: WriteTier(session).restart_service(DONT_CARE_SERVICE),
                       even=RunLost)
        ) \
        .then(
            the_same_error_reached_the_caller(failure)
        )


@pytest.mark.unit
def test_a_write_client_waits_for_an_answer_as_long_as_it_is_told() -> None:
    # Above the slowest tool this tier serves, a restart: waited for less, a
    # restart still being made is handed to a person as lost. The figure is its
    # process's, which the settings give it, and not one the client keeps.
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(DONT_CARE_ENDPOINT, answered_within=SOME_ANSWER_BOUND,
                              holding=Holding(), receipts=_dont_care_receipts(),
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_waiting(builds, SOME_ANSWER_BOUND)
        )


@pytest.mark.unit
def test_a_write_client_is_given_no_session_by_a_tier_of_another_contract() -> None:
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(DONT_CARE_ENDPOINT, answered_within=DONT_CARE_ANSWER_BOUND,
                              holding=Holding(), receipts=_dont_care_receipts(),
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_speaking(builds, WRITE_TIER_CONTRACT)
        )


@pytest.mark.unit
def test_a_write_client_makes_its_calls_for_the_run_its_process_holds() -> None:
    # The very holding the process walks its runs under, and not one like it:
    # the client reads the claim off it as each call is made, so one built on
    # any other would name no claim, and every change would be refused.
    the_process_holding = Holding()

    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(DONT_CARE_ENDPOINT, answered_within=DONT_CARE_ANSWER_BOUND,
                              holding=the_process_holding, receipts=_dont_care_receipts(),
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_holding(builds, the_process_holding)
        )


@pytest.mark.unit
def test_a_write_client_hands_its_answered_calls_to_the_receipts_its_process_keeps() -> None:
    # The very ones the process built over the run it holds: a client filing
    # anywhere else leaves every change in no log, and nothing says so.
    the_process_s_receipts = _dont_care_receipts()

    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: write_mcp(DONT_CARE_ENDPOINT, answered_within=DONT_CARE_ANSWER_BOUND,
                              holding=Holding(), receipts=the_process_s_receipts,
                              builds_client=builds)
        ) \
        .then(
            _it_was_built_filing_with(builds, the_process_s_receipts)
        )


@pytest.mark.unit
def test_leaving_the_tier_closes_its_session() -> None:
    # A process holds the tier for its life and leaves it on the way out; a
    # session left open is a thread and a socket nobody owns.
    Scenario() \
        .given(
            session := create_autospec(McpClient, instance=True)
        ) \
        .when(
            lambda: _held_and_left(WriteTier(session))
        ) \
        .then(
            _the_session_was_closed(session)
        )


def _held_and_left(tier: WriteTier) -> None:
    with tier:
        pass


def _the_session_was_closed(session: Any) -> Assertion[None]:
    def assertion(dont_care_left: None) -> bool:
        if session.close.call_count != 1:
            raise AssertionError(
                f"Expected leaving the tier to close its session once, and it was closed "
                f"{session.close.call_count} time(s)."
            )

        return True

    return assertion


def _a_session_answering_anything() -> Any:
    """A session whose every call is answered, with something no write reads -
    for the cases about how a write is asked rather than what comes back."""
    return create_autospec(McpClient, instance=True)


def _a_session_answering(answer: object) -> Any:
    """A session whose every call is answered `answer`, already read."""
    session = create_autospec(McpClient, instance=True)
    session.call.return_value = answer

    return session


def _a_session_read_as_answering(answer: object) -> Any:
    """A session whose every call is answered `answer` over the wire, read as
    whoever asked says to read it."""
    def answering(dont_care_tool: str, returns: Callable[[Any], object],
                  **dont_care_arguments: object) -> object:
        return returns(answer)

    session = create_autospec(McpClient, instance=True)
    session.call.side_effect = answering

    return session


def _written_for(its: ChangeKind[Any, Any]) -> _Written:
    """What is written here for the kind of `its`, or a failure naming it: its
    calls are believed only once the tools they are to ask are written."""
    if its.action not in WRITTEN_HERE:
        raise AssertionError(
            f"Expected the tools [{its.action.__name__}] is asked through to be written "
            f"here, and none are."
        )

    return WRITTEN_HERE[its.action]


def _handed(written: _Written, question: str) -> Any:
    """What `question` is asked with beside the row: what is asked for, the plan
    of it, or the record of it made."""
    match question:
        case "plan":
            return written.asked
        case "make" | "was_made":
            return Planned(descriptor=written.undo, since=THE_PLATFORM_S_TIME)
        case _:
            return written.undo


def _answered(undo: UndoDescriptor, question: str) -> dict[str, object]:
    """What the tier answers `question` with over the wire, where the change it
    speaks of is the one `undo` puts back."""
    match question:
        case "plan":
            return Planned(descriptor=undo, since=THE_PLATFORM_S_TIME).model_dump(mode="json")
        case "was_made":
            return Made(descriptor=undo, made_at=THE_PLATFORM_S_TIME).model_dump(mode="json")
        case _:
            return undo.model_dump(mode="json")


def _what_the_refusal_names(written: _Written, answered: UndoDescriptor,
                            question: str) -> list[str]:
    """What refusing `answered` says. A write's is the client's own sentence: the
    tool that answered so, and what it answered. A plan and a claim's change are
    refused by the record they are read as, which names the kind it met."""
    match question:
        case "make":
            return [f"[{written.tools['make']}]", f"[{answered.kind}]"]
        case _:
            return [f"'{answered.kind}'"]


def _its_arguments(written: _Written, question: str) -> dict[str, object]:
    """What the tier is to be asked `question` with, by the names its tool has: a
    plan or a record whole, as JSON, and never as fields somebody picked."""
    match question:
        case "plan":
            return written.asked_with
        case "make":
            return {"planned": _handed(written, question).model_dump(mode="json"),
                    **written.beside_the_plan}
        case "was_made":
            return {"planned": _handed(written, question).model_dump(mode="json")}
        case _:
            return {"descriptor": written.undo.model_dump(mode="json")}


def _no_tool_was_called(session: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if session.call.call_args_list:
            raise AssertionError(
                f"Expected no tool to be called, got {session.call.call_args_list}."
            )

        return True

    return assertion


def _a_session_raising(failure: BaseException) -> Any:
    """A session whose every call fails with `failure`, as the transport
    raises it."""
    session = create_autospec(McpClient, instance=True)
    session.call.side_effect = failure

    return session


def _a_call_refused(words: str, *, carrying: Mapping[str, Any] | None) -> McpToolError:
    """A tool's refusal as the transport raises it, `carrying` what the tier said for
    this client to read. What it speaks for is the transport's to act on, and is read
    by nothing here."""
    return McpToolError(words, CallRefused(words, speaks_for=RefusedFor.THAT_CALL,
                                           carried=carrying))


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(dont_care_raised: object) -> bool:
        if caplog.records:
            raise AssertionError(f"Expected nothing logged, got {caplog.messages}.")

        return True

    return assertion


def _it_was_refused_with(expected: ChangeRefusal) -> Assertion[Exception | None]:
    """The domain's refusal was raised, carrying `expected` whole and saying
    its words."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused):
            raise AssertionError(
                f"Expected the call to raise a ChangeRefused carrying {expected!r}, and it "
                f"raised {raised!r}."
            )

        if raised.refusal != expected or str(raised) != expected.words:
            raise AssertionError(
                f"Expected the refusal raised to carry {expected!r} and say "
                f"[{expected.words}], and it carried {raised.refusal!r} saying [{raised}]."
            )

        return True

    return assertion


def _it_was_unknown_saying(expected: str) -> Assertion[Exception | None]:
    """An outcome nobody knows was raised, in the transport's words."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, OutcomeUnknown) or str(raised) != expected:
            raise AssertionError(
                f"Expected the call to raise OutcomeUnknown saying [{expected}], and it "
                f"raised {raised!r}."
            )

        return True

    return assertion


def _it_was_asked(session: Any, *, kind: Asking) -> Assertion[object]:
    """The one call made said what kind of call it is - a read, a change that
    may be asked again, or a change asked once - and said it outright, rather
    than leaving it to whatever the transport assumes."""
    def assertion(dont_care_result: object) -> bool:
        if not session.call.called:
            raise AssertionError(f"Expected one call asked as [{kind}], and none was made.")

        said = session.call.call_args.kwargs.get("asking", "nothing")

        if said is not kind:
            raise AssertionError(
                f"Expected [{session.call.call_args.args[0]}] asked as [{kind}], and it was "
                f"asked as [{said}]."
            )

        return True

    return assertion


def _the_tier_was_asked(session: Any, tool: str, asking: Asking,
                        arguments: dict[str, object]) -> Assertion[object]:
    """The one call made asked `tool` as `asking`, with `arguments` and nothing
    beside them."""
    def assertion(dont_care_result: object) -> bool:
        wanted = [(tool, asking, arguments)]
        asked = [(made.args[0], made.kwargs.get("asking"),
                  {name: value for name, value in made.kwargs.items() if name != "asking"})
                 for made in session.call.call_args_list]

        if asked != wanted:
            raise AssertionError(f"Expected the tier asked {wanted}, got {asked}.")

        return True

    return assertion


def _dont_care_receipts() -> Any:
    """What keeps the calls' receipts, asked nothing by the client a case builds."""
    return create_autospec(Receipts, instance=True)


def _it_was_built_filing_with(builds: Any, receipts: Any) -> Assertion[object]:
    """The one client built was handed `receipts`, and not ones like them."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError("Expected a client built filing with the process's receipts, "
                                 "and none was built.")

        files_with = builds.call_args.kwargs.get("receipts")

        if files_with is not receipts:
            raise AssertionError(f"Expected the client built filing with [{receipts!r}], and it "
                                 f"was built filing with [{files_with!r}].")

        return True

    return assertion


def _it_was_built_speaking(builds: Any, contract: int) -> Assertion[object]:
    """The one client built was told which contract its tier speaks."""
    def assertion(dont_care_client: object) -> bool:
        speaks = builds.call_args.kwargs.get("contract") if builds.call_args else None

        if speaks != contract:
            raise AssertionError(f"Expected a client built speaking contract [{contract}], "
                                 f"got [{speaks}].")

        return True

    return assertion


def _it_was_built_waiting(builds: Any, seconds: float) -> Assertion[object]:
    """The one client built was told to wait `seconds` for each answer."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError(
                f"Expected a client built waiting [{seconds}]s for an answer, and none was "
                f"built."
            )

        waits = builds.call_args.kwargs.get("answered_within")

        if waits != seconds:
            raise AssertionError(
                f"Expected the client built waiting [{seconds}]s for an answer, and it "
                f"was built waiting [{waits}]s."
            )

        return True

    return assertion


def _it_was_built_holding(builds: Any, expected: Holding) -> Assertion[object]:
    """The one client built was handed `expected` itself, to read the claim held
    from."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError(
                "Expected a client built on the holding its process walks under, and none "
                "was built."
            )

        held = builds.call_args.kwargs.get("holding")

        if held is not expected:
            raise AssertionError(
                f"Expected the client built on the very holding its process walks under, "
                f"[{expected!r}], and it was built on [{held!r}]."
            )

        return True

    return assertion
