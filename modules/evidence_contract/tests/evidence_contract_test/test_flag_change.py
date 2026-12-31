"""A recorded flag toggle, and what a row stored before Argus could say whose it was
reads as.

`made_by_argus` is worked out by the provider's adapter from who the provider
says made the change. A toggle recorded before the adapter said so - in an
incident's events, which are kept - said nothing about it, and nothing is not a
"no": read as `False`, a toggle Argus made would come back as somebody else's.

A flag's state has one spelling wherever Argus names one - the action taken, the
one put back, the write tier's refusal, the page's toggles - because two
spellings of one state read as two different things having happened.

And a change to who gets a flag beside the switches: held in one history with them,
told from them by what it says, and left out where somebody asks which way a flag went.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Scenario, the_answer_was
from evidence_contract import (
    AudienceChange,
    FlagChange,
    FlagHistory,
    RecordedFlagChange,
    flag_state_name,
    the_switches_among,
)

SOME_MOMENT = datetime(2026, 8, 20, 11, 5, tzinfo=UTC)


@pytest.mark.unit
def test_a_toggle_recorded_without_saying_whose_it_was_reads_as_nobody_can_say() -> None:
    Scenario() \
        .given(
            a_toggle_recorded_before_it_was_said := {
                "flag": "monthly-spend-feature",
                "enabled": True,
                "occurred_at": "2026-08-20T11:04:38Z",
                "actor": "dont-care-actor"
            }
        ) \
        .when(
            lambda: FlagChange.model_validate(a_toggle_recorded_before_it_was_said).made_by_argus
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("enabled", "said"), [(True, "ON"), (False, "OFF")], ids=["on", "off"])
def test_a_flags_state_is_said_in_capitals(*, enabled: bool, said: str) -> None:
    # Capitals, so a state stands out from the prose around it rather than
    # reading as the word "on".
    Scenario() \
        .given(enabled) \
        .when(lambda: flag_state_name(enabled=enabled)) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_a_history_holds_switches_and_changes_of_who_gets_a_flag_as_what_each_is() -> None:
    some_switch = FlagChange(flag="monthly-spend-feature", enabled=True, occurred_at=SOME_MOMENT)
    some_change_of_who_gets_it = AudienceChange(flag="monthly-spend-feature", before="5% of users",
                                                after="everybody", occurred_at=SOME_MOMENT)

    Scenario() \
        .given(written := FlagHistory(changes=[some_switch, some_change_of_who_gets_it],
                                      since=SOME_MOMENT, until=SOME_MOMENT).model_dump_json()) \
        .when(lambda: FlagHistory.model_validate_json(written).changes) \
        .then(the_answer_was([some_switch, some_change_of_who_gets_it]))


@pytest.mark.unit
def test_the_switches_among_changes_leave_out_who_gets_a_flag_and_keep_their_order() -> None:
    switched_on = FlagChange(flag="monthly-spend-feature", enabled=True, occurred_at=SOME_MOMENT)
    switched_off = FlagChange(flag="monthly-spend-feature", enabled=False, occurred_at=SOME_MOMENT)
    dont_care_change_of_who_gets_it = AudienceChange(
        flag="monthly-spend-feature", before="5% of users", after="everybody",
        occurred_at=SOME_MOMENT
    )
    changes: list[RecordedFlagChange] = [
        switched_on, dont_care_change_of_who_gets_it, switched_off
    ]

    Scenario() \
        .given(changes) \
        .when(lambda: the_switches_among(changes)) \
        .then(the_answer_was([switched_on, switched_off]))
