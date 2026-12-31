"""What else was changed while a change of Argus's was watched: the two histories read
over the wait, and whose changes in them could have brought the service back."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeKind,
    FlagChange,
    RecordedFlagChange,
    Window,
    as_a_change,
)
from mitigation.actions import Action
from mitigation.changed_beside import (
    ReadWhatElseChanged,
    WhatElseChanged,
    in_words,
    what_else_changed,
    what_else_changed_beside,
)
from mitigation.recent_changes import DeploymentsBetween, FlagChangesSince
from mitigation_contract import RollBackDeployment

from mitigation_test.framework.builders import an_action_restarting, an_action_setting

THE_WAIT_BEGAN = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)
THE_WAIT_ENDED = THE_WAIT_BEGAN + timedelta(minutes=5)

SOME_SERVICE = "io-shop"
SOME_DEPENDENCY = "io-summary"
SOME_FLAG = "monthly-spend-feature"
SOME_FAILURE = "the provider answered 503"

@pytest.mark.unit
def test_both_histories_are_read_over_the_wait_with_argus_s_own_left_out() -> None:
    a_minute_in = THE_WAIT_BEGAN + timedelta(minutes=1)
    two_minutes_in = THE_WAIT_BEGAN + timedelta(minutes=2)
    somebody_s_toggle = _a_toggle(at=two_minutes_in, made_by_argus=False)
    a_person_s_rollback = _a_deployment(at=a_minute_in)

    Scenario() \
        .given(
            flag_changes := _toggles_reported(_a_toggle(at=a_minute_in, made_by_argus=True),
                                              somebody_s_toggle),
            deployments := _deployments_reported(a_person_s_rollback)
        ) \
        .when(
            lambda: what_else_changed(SOME_SERVICE, since=THE_WAIT_BEGAN,
                                      flag_changes=flag_changes, deployments=deployments,
                                      now=lambda: THE_WAIT_ENDED)
        ) \
        .then(all_of(
            the_answer_was(WhatElseChanged(
                changes=[a_person_s_rollback, as_a_change(somebody_s_toggle)], unread=[]
            )),
            _it_was_asked(flag_changes, service=SOME_SERVICE, since=THE_WAIT_BEGAN),
            _it_was_asked(deployments, service=SOME_SERVICE,
                          window=Window(start=THE_WAIT_BEGAN, end=THE_WAIT_ENDED),
                          excluding_argus_s_own=True)
        ))


@pytest.mark.unit
def test_a_toggle_nobody_can_say_of_is_kept() -> None:
    nobody_can_say_whose = _a_toggle(at=THE_WAIT_BEGAN, made_by_argus=None)

    Scenario() \
        .given(
            flag_changes := _toggles_reported(nobody_can_say_whose)
        ) \
        .when(
            lambda: what_else_changed(SOME_SERVICE, since=THE_WAIT_BEGAN,
                                      flag_changes=flag_changes,
                                      deployments=_deployments_reported(),
                                      now=lambda: THE_WAIT_ENDED)
        ) \
        .then(
            the_answer_was(WhatElseChanged(changes=[as_a_change(nobody_can_say_whose)],
                                           unread=[]))
        )


@pytest.mark.unit
def test_a_change_of_who_gets_a_flag_is_among_what_else_changed() -> None:
    somebody_s = AudienceChange(flag=SOME_FLAG, before="everybody", after="5% of users",
                                occurred_at=THE_WAIT_BEGAN, made_by_argus=False)

    Scenario() \
        .given(
            flag_changes := _toggles_reported(somebody_s)
        ) \
        .when(
            lambda: what_else_changed(SOME_SERVICE, since=THE_WAIT_BEGAN,
                                      flag_changes=flag_changes,
                                      deployments=_deployments_reported(),
                                      now=lambda: THE_WAIT_ENDED)
        ) \
        .then(
            the_answer_was(WhatElseChanged(changes=[as_a_change(somebody_s)], unread=[]))
        )


@pytest.mark.unit
def test_a_history_that_did_not_answer_takes_nothing_from_the_other() -> None:
    a_person_s_rollback = _a_deployment(at=THE_WAIT_BEGAN)

    Scenario() \
        .given(
            the_flags_are_away := create_autospec(
                FlagChangesSince, side_effect=ConnectionError(SOME_FAILURE)
            )
        ) \
        .when(
            lambda: what_else_changed(SOME_SERVICE, since=THE_WAIT_BEGAN,
                                      flag_changes=the_flags_are_away,
                                      deployments=_deployments_reported(a_person_s_rollback),
                                      now=lambda: THE_WAIT_ENDED)
        ) \
        .then(
            the_answer_was(WhatElseChanged(
                changes=[a_person_s_rollback],
                unread=[f"the flag changes of [{SOME_SERVICE}] could not be read: {SOME_FAILURE}"]
            ))
        )


@pytest.mark.unit
def test_a_deploy_history_that_did_not_answer_is_said() -> None:
    Scenario() \
        .given(
            the_platform_is_away := create_autospec(
                DeploymentsBetween, side_effect=ConnectionError(SOME_FAILURE)
            )
        ) \
        .when(
            lambda: what_else_changed(SOME_SERVICE, since=THE_WAIT_BEGAN,
                                      flag_changes=_toggles_reported(),
                                      deployments=the_platform_is_away,
                                      now=lambda: THE_WAIT_ENDED)
        ) \
        .then(
            the_answer_was(WhatElseChanged(
                changes=[],
                unread=[f"the deployments of [{SOME_SERVICE}] could not be read: {SOME_FAILURE}"]
            ))
        )


# Whether the subject still stands as Argus left it was asked by now, and where nobody can
# say whose a change is, Argus's own is in the history as anybody's.
@pytest.mark.unit
@pytest.mark.parametrize(
    ("action", "its_own", "somebody_s"),
    [
        pytest.param(
            an_action_setting(SOME_FLAG, enabled=False),
            ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=THE_WAIT_BEGAN,
                        reference=SOME_FLAG, summary="dont-care-summary"),
            ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=THE_WAIT_BEGAN,
                        reference="some-other-flag", summary="dont-care-summary"),
            id="flag"
        ),
        # Argus switches a flag and never changes who gets it, so that is somebody's.
        pytest.param(
            an_action_setting(SOME_FLAG, enabled=False),
            ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=THE_WAIT_BEGAN,
                        reference=SOME_FLAG, summary="dont-care-summary"),
            ChangeEvent(kind=ChangeKind.FLAG_AUDIENCE, occurred_at=THE_WAIT_BEGAN,
                        reference=SOME_FLAG, summary="dont-care-summary"),
            id="who-gets-its-flag"
        ),
        pytest.param(
            RollBackDeployment(service=SOME_SERVICE),
            ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=THE_WAIT_BEGAN,
                        reference="9b1c4e7", summary="dont-care-summary"),
            ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=THE_WAIT_BEGAN,
                        reference=SOME_FLAG, summary="dont-care-summary"),
            id="rollback"
        )
    ]
)
def test_a_change_to_the_action_s_own_subject_is_left_out(action: Action,
                                                          its_own: ChangeEvent,
                                                          somebody_s: ChangeEvent) -> None:
    Scenario() \
        .given(
            read := _a_read_answering({SOME_SERVICE: WhatElseChanged([its_own, somebody_s], [])})
        ) \
        .when(
            lambda: what_else_changed_beside(action, read, watched=SOME_SERVICE,
                                             since=THE_WAIT_BEGAN)
        ) \
        .then(
            the_answer_was(WhatElseChanged(changes=[somebody_s], unread=[]))
        )


@pytest.mark.unit
def test_an_action_on_a_dependency_asks_of_both_services() -> None:
    on_the_paged_one = _a_deployment(at=THE_WAIT_BEGAN + timedelta(minutes=2))
    on_the_dependency = _a_deployment(at=THE_WAIT_BEGAN + timedelta(minutes=1))
    some_reason = "the flags could not be read"

    Scenario() \
        .given(
            read := _a_read_answering({
                SOME_SERVICE: WhatElseChanged([on_the_paged_one], []),
                SOME_DEPENDENCY: WhatElseChanged([on_the_dependency], [some_reason])
            })
        ) \
        .when(
            lambda: what_else_changed_beside(an_action_restarting(SOME_DEPENDENCY), read,
                                             watched=SOME_SERVICE, since=THE_WAIT_BEGAN)
        ) \
        .then(
            the_answer_was(WhatElseChanged(changes=[on_the_dependency, on_the_paged_one],
                                           unread=[some_reason]))
        )


@pytest.mark.unit
def test_an_action_on_the_paged_service_asks_of_it_once() -> None:
    Scenario() \
        .given(
            read := _a_read_answering({SOME_SERVICE: WhatElseChanged([], [])})
        ) \
        .when(
            lambda: what_else_changed_beside(an_action_restarting(SOME_SERVICE), read,
                                             watched=SOME_SERVICE, since=THE_WAIT_BEGAN)
        ) \
        .then(
            _it_was_asked(read, SOME_SERVICE, since=THE_WAIT_BEGAN)
        )


@pytest.mark.unit
def test_each_change_is_said_with_when_and_by_whom_where_that_is_known() -> None:
    by_a_person = ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=THE_WAIT_BEGAN,
                              reference="9b1c4e7", summary="deployed revision 9b1c4e7",
                              actor="some-responder")
    by_nobody_named = ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=THE_WAIT_ENDED,
                                  reference=SOME_FLAG,
                                  summary=f"feature flag {SOME_FLAG} was switched off")

    Scenario() \
        .given(
            changes := [by_a_person, by_nobody_named]
        ) \
        .when(
            lambda: in_words(changes)
        ) \
        .then(
            the_answer_was("deployed revision 9b1c4e7 at 2026-09-04T22:15:00Z by some-responder, "
                           f"and feature flag {SOME_FLAG} was switched off at "
                           "2026-09-04T22:20:00Z")
        )


def _a_toggle(*, at: datetime, made_by_argus: bool | None) -> FlagChange:
    return FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=at,
                      made_by_argus=made_by_argus)


def _a_deployment(*, at: datetime) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=at, reference="26f1d7e",
                       summary="dont-care-summary")


def _toggles_reported(*changes: RecordedFlagChange) -> MagicMock:
    fetch: MagicMock = create_autospec(FlagChangesSince, return_value=list(changes))

    return fetch


def _deployments_reported(*deployments: ChangeEvent) -> MagicMock:
    fetch: MagicMock = create_autospec(DeploymentsBetween, return_value=list(deployments))

    return fetch


def _a_read_answering(of_each: dict[str, WhatElseChanged]) -> MagicMock:
    def answered(service: str, /, *, since: datetime) -> WhatElseChanged:
        return of_each[service]

    read: MagicMock = create_autospec(ReadWhatElseChanged, side_effect=answered)

    return read


def _it_was_asked(read: MagicMock, *positional: Any, **named: Any) -> Assertion[object]:
    """Asked exactly once, and with these."""
    def assertion(_answer: object) -> bool:
        asked = [(call.args, call.kwargs) for call in read.call_args_list]

        if asked != [(positional, named)]:
            raise AssertionError(
                f"Expected one question, with [{positional}] and [{named}], got {asked}."
            )

        return True

    return assertion
