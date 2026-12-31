"""Something that changed before the incident did, and how little it may say.

The third retrieval channel, and the only one whose rows Argus does not
produce: a deploy pipeline or a flag provider reports them, each in its own
shape and its own level of detail. So the rules here divide into what a source
may omit and still be believed, and what it may not. And when two readings are
one change: the same thing, moved the same way, at the same instant, however
each spelled the instant.

It may omit who. A pipeline that does not name the person who triggered a
release still reports a real release, and dropping it for want of a name would
lose the evidence the channel exists for.

It may not omit when, nor invent a kind. The channel answers "what changed
*before* this started", which an undated change cannot answer at all - and a
model weighing a deploy against a flag flip needs those to be two distinct
values rather than two spellings that happen to differ.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import parse_iso, to_iso
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeIdentity,
    ChangeKind,
    FlagChange,
    as_a_change,
    the_identity_of_change,
)
from pydantic import ValidationError

DONT_CARE_REFERENCE = "9f4c1e7b2a"
DONT_CARE_SUMMARY = "deployed something"

SOME_MOMENT = datetime(2026, 8, 20, 11, 5, tzinfo=UTC)
SOME_REVISION = "9f4c1e7b2a"
ANOTHER_REVISION = "3b8d0a51c6"
# A second on: a flag's move is read to the second, so two moves inside one
# second come back at one instant, and two a second apart do not.
A_SECOND_LATER = SOME_MOMENT + timedelta(seconds=1)


@pytest.mark.unit
def test_a_deploy_event_carries_what_changed_and_when() -> None:
    some_moment = to_iso(SOME_MOMENT)
    some_revision = "9f4c1e7b2a"

    Scenario() \
        .given(
            some_deploy := (some_moment, some_revision)
        ) \
        .when(
            lambda: a_deploy_at(some_deploy[0], reference=some_deploy[1])
        ) \
        .then(
            _it_recorded(
                kind=ChangeKind.DEPLOY, occurred_at=SOME_MOMENT, reference=some_revision
            )
        )


@pytest.mark.unit
def test_a_change_event_needs_no_actor() -> None:
    # A source that does not say who triggered a change still reports a real
    # change - dropping it for want of a name would lose the evidence.
    Scenario() \
        .given(
            dont_care_moment := an_iso_minute()
        ) \
        .when(
            lambda: ChangeEvent(
                kind=ChangeKind.DEPLOY,
                occurred_at=parse_iso(dont_care_moment),
                reference=DONT_CARE_REFERENCE,
                summary=DONT_CARE_SUMMARY
            )
        ) \
        .then(
            _nothing_was_assumed_about("actor", "revision_source")
        )


@pytest.mark.unit
def test_a_change_recorded_with_a_source_still_loads_and_carries_none() -> None:
    # `source` was a deploy's repository and path run together, which is no
    # page GitHub serves, and nothing read it - except a model, shown it on
    # every deploy. Where a deploy can be opened is `revision_source`. A change
    # recorded before it went still loads: an incident's events are kept.
    Scenario() \
        .given(
            a_change_recorded_with_a_source := {
                "kind": ChangeKind.DEPLOY,
                "occurred_at": an_iso_minute(),
                "reference": DONT_CARE_REFERENCE,
                "summary": DONT_CARE_SUMMARY,
                "source": "https://github.com/kuki/k8s-configs/apps/io-shop"
            }
        ) \
        .when(
            lambda: ChangeEvent.model_validate(a_change_recorded_with_a_source).model_dump()
        ) \
        .then(
            _it_carries_no("source")
        )


@pytest.mark.unit
def test_a_change_event_without_a_time_is_rejected() -> None:
    # The whole channel exists to answer "what changed *before* this started",
    # which an undated change cannot answer.
    #
    # Validated from a dict rather than constructed: this is what arrives from
    # a vendor's response, where nothing has checked the shape yet. Calling the
    # constructor with a field missing would not type-check, which is the
    # point - the failure being guarded against can only come from outside.
    Scenario() \
        .given(
            a_change_with_no_time := {
                "kind": ChangeKind.DEPLOY,
                "reference": DONT_CARE_REFERENCE,
                "summary": DONT_CARE_SUMMARY
            }
        ) \
        .when(
            attempting(lambda: ChangeEvent.model_validate(a_change_with_no_time))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("occurred_at")
            )
        )


@pytest.mark.unit
def test_a_kind_outside_the_taxonomy_is_rejected() -> None:
    # The kind is a closed set for the same reason `FailureMode` is: a model
    # weighing a deploy against a flag flip needs the two to be distinct
    # values, not free text that happens to differ.
    some_kind_of_non_ChangeKind_type = "kukibuki"

    Scenario() \
        .given(
            a_change_of_no_known_kind := {
                "kind": some_kind_of_non_ChangeKind_type,
                "occurred_at": an_iso_minute(),
                "reference": DONT_CARE_REFERENCE,
                "summary": DONT_CARE_SUMMARY
            }
        ) \
        .when(
            attempting(lambda: ChangeEvent.model_validate(a_change_of_no_known_kind))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("kind")
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("made_by_argus", [True, False, None],
                         ids=["argus", "somebody else", "nobody can say"])
def test_a_flag_toggle_offered_as_a_change_never_says_whether_argus_made_it(
    *, made_by_argus: bool | None
) -> None:
    # A change is evidence put to a model, and whether Argus made a toggle is a
    # fact code acts on - a model told it would weigh Argus's own revert as a
    # cause, or rule one out on Argus's say-so. The author is evidence; the
    # verdict on it is not.
    Scenario() \
        .given(
            some_toggle := FlagChange(
                flag=DONT_CARE_REFERENCE,
                enabled=True,
                occurred_at=parse_iso(an_iso_minute()),
                actor="some-actor",
                made_by_argus=made_by_argus
            )
        ) \
        .when(
            lambda: as_a_change(some_toggle).model_dump()
        ) \
        .then(
            _it_carries_no("made_by_argus")
        )


@pytest.mark.unit
def test_two_readings_spelling_one_instant_differently_are_one_change() -> None:
    # A flag's move comes back from the change channel and from the flag
    # history both, and the two may spell its instant differently.
    a_reading_spelled_in_full = a_deploy_at(SOME_MOMENT.isoformat(), reference=SOME_REVISION)
    a_reading_spelled_short = a_deploy_at(to_iso(SOME_MOMENT), reference=SOME_REVISION)

    Scenario() \
        .given(
            a_pair_spelled_two_ways := (a_reading_spelled_in_full, a_reading_spelled_short)
        ) \
        .when(
            lambda: {the_identity_of_change(reading) for reading in a_pair_spelled_two_ways}
        ) \
        .then(
            _they_are_one_change()
        )


@pytest.mark.unit
@pytest.mark.parametrize("what_differs", [
    {"kind": ChangeKind.FLAG_TOGGLE},
    {"reference": ANOTHER_REVISION},
    {"summary": f"deployed {ANOTHER_REVISION}"},
    {"occurred_at": A_SECOND_LATER}
], ids=["what-kind-of-change", "what-it-changed", "how-it-changed-it", "when"])
def test_two_readings_differing_in_what_how_or_when_are_two_changes(
    what_differs: dict[str, object]
) -> None:
    # Any one of these alone makes another change. A flag switched on and off
    # inside one second, for one, is two moves at one instant, told apart only
    # by which way each went.
    a_reading = a_deploy_at(to_iso(SOME_MOMENT), reference=SOME_REVISION)
    another_reading = a_reading.model_copy(update=what_differs)

    Scenario() \
        .given(
            a_pair_of_readings := (a_reading, another_reading)
        ) \
        .when(
            lambda: {the_identity_of_change(reading) for reading in a_pair_of_readings}
        ) \
        .then(
            _they_are_two_changes()
        )


def an_iso_minute() -> str:
    some_year = 2026
    some_month = 8
    some_day = 20
    some_hour = 11
    some_minute = 0
    return to_iso(datetime(
        some_year, some_month, some_day, some_hour, some_minute, tzinfo=UTC))


def a_deploy_at(occurred_at: str, reference: str) -> ChangeEvent:
    """A deploy as it is read off the wire, its moment spelled as `occurred_at` is."""
    some_summary = f"deployed {reference}"
    some_actor = "kuki"

    return ChangeEvent.model_validate({
        "kind": ChangeKind.DEPLOY,
        "occurred_at": occurred_at,
        "reference": reference,
        "summary": some_summary,
        "actor": some_actor
    })


def _it_recorded(kind: ChangeKind,
                 occurred_at: datetime,
                 reference: str) -> Assertion[ChangeEvent]:
    """The three fields that make a change usable as evidence, together.

    Together rather than one at a time, because what a reader does with a
    change is weigh all three at once - a row with the right revision at the
    wrong minute is worse than no row, and a run of assertions that stopped at
    the first failure would report whichever happened to be checked first.
    """
    def assertion(change: ChangeEvent) -> bool:
        wanted = {"kind": kind, "occurred_at": occurred_at, "reference": reference}
        wrong = {
            field: (expected, getattr(change, field))
            for field, expected in wanted.items()
            if getattr(change, field) != expected
        }
        if wrong:
            raise AssertionError(
                f"Expected the change to record [{wanted}], and [{wrong}] differed "
                f"(expected, got)."
            )

        return True

    return assertion


def _it_carries_no(field: str) -> Assertion[dict[str, object]]:
    def assertion(change: dict[str, object]) -> bool:
        if field in change:
            raise AssertionError(f"Expected the change to carry no [{field}], and it "
                                 f"carried [{change[field]}].")

        return True

    return assertion


def _they_are_one_change() -> Assertion[set[ChangeIdentity]]:
    """The readings' identities, gathered as keys are, come to one."""
    def assertion(identities: set[ChangeIdentity]) -> bool:
        if len(identities) != 1:
            raise AssertionError(f"Expected the readings to be one change, got [{identities}].")

        return True

    return assertion


def _they_are_two_changes() -> Assertion[set[ChangeIdentity]]:
    """The readings' identities, gathered as keys are, come to two."""
    def assertion(identities: set[ChangeIdentity]) -> bool:
        if len(identities) != 2:
            raise AssertionError(f"Expected the readings to be two changes, got [{identities}].")

        return True

    return assertion


def _nothing_was_assumed_about(*fields: str) -> Assertion[ChangeEvent]:
    """That each named field came back `None` rather than filled in.

    Named together rather than checked one at a time, because the claim is
    about the model's posture towards what the source did not say - and a
    field that quietly grew a default would pass a test written about its
    neighbour.
    """
    def assertion(change: ChangeEvent) -> bool:
        assumed = {field: getattr(change, field) for field in fields}
        filled = {field: value for field, value in assumed.items() if value is not None}

        if filled:
            raise AssertionError(f"Expected nothing assumed, got [{filled}].")

        return True

    return assertion


@pytest.mark.unit
def test_a_change_of_who_gets_a_flag_is_said_with_who_did_and_who_does() -> None:
    # Of a kind of its own: said as a toggle, it would be of a flag that was on
    # before it and after.
    some_flag, some_actor = "monthly-spend-feature", "dana"

    Scenario() \
        .given(changed := AudienceChange(flag=some_flag, before="5% of users", after="everybody",
                                         occurred_at=SOME_MOMENT, actor=some_actor,
                                         made_by_argus=False)) \
        .when(lambda: as_a_change(changed)) \
        .then(the_answer_was(ChangeEvent(
            kind=ChangeKind.FLAG_AUDIENCE,
            occurred_at=SOME_MOMENT,
            reference=some_flag,
            summary=f"who gets feature flag {some_flag} was changed from 5% of users to everybody",
            actor=some_actor
        )))
