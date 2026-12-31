"""What becomes of the alerts that joined an incident, as its run settles.

The alert of a rule that stopped firing goes with the incident. Any other is taken up: its
rule still fires, or could not be asked, or it came after its rule was asked. After a
withdrawal none is, and each is left with whoever withdrew the incident. And one that cannot
be read is said rather than lost.
"""

from __future__ import annotations

from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from core import utc_now
from core.models import (
    ALERT_FIRING,
    NOTIFICATION_KEY,
    Alert,
    IncidentStatus,
    Reference,
)
from core.stored import NewerShape
from incident_events import JoinedAlertOutcome, JoinedAlertSettled
from incident_record import (
    RuleAnswer,
    events_into_connection,
    joined_alerts,
    start_incident,
)
from incident_record.repository import events, incidents, references, runs
from postgres import connect_from_env, unit_of_work

SOME_SERVICE = "kuki-service"
SOME_RULE = "latency-rule"
SOME_NAME = "HighLatency"
SOME_FIRING = Reference(source="some-monitor", kind=ALERT_FIRING,
                        value="fp-2@2026-10-14T16:02:00Z")
A_LATER_FIRING = Reference(source="some-monitor", kind=ALERT_FIRING,
                           value="fp-2@2026-10-14T16:40:00Z")
SOME_PAGE_KEY = Reference(source="some-monitor", kind=NOTIFICATION_KEY, value="some-page-key")
THE_FIRST_RULE_S = Alert(service=SOME_SERVICE, alert_name="HighErrorRate", rule="errors-rule")
SOME_ALERT = Alert(service=SOME_SERVICE, alert_name=SOME_NAME, rule=SOME_RULE,
                   references=(SOME_FIRING, SOME_PAGE_KEY))
SOME_REASON = "the alerting platform did not answer"


@pytest.mark.component
def test_the_alert_of_a_rule_that_stopped_goes_with_its_incident() -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STOPPED)
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_said(JoinedAlertOutcome.STOPPED),
            _the_account_says_as_much(incident_id),
            _incidents_opened_are(1),
            _nothing_is_left_to_ask_after(incident_id)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("became", "because"), [
    (JoinedAlertOutcome.STILL_FIRING, None),
    (JoinedAlertOutcome.COULD_NOT_BE_ASKED, SOME_REASON)
])
def test_the_alert_of_a_rule_not_known_to_have_stopped_opens_an_incident_of_its_own(
        became: JoinedAlertOutcome, because: str | None) -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            answers := _each_answered(incident_id, became, because)
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_said(became, because=because),
            _the_account_says_as_much(incident_id),
            _it_was_taken_up_by_an_incident_of(SOME_ALERT),
            _incidents_opened_are(2),
            _nothing_is_left_to_ask_after(incident_id)
        ))


@pytest.mark.component
def test_of_two_alerts_whose_rules_still_fire_the_second_joins_the_incident_of_the_first(
) -> None:
    another = Alert(service=SOME_SERVICE, alert_name="Saturation", rule="saturation-rule")

    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, another,
                                                  ended=IncidentStatus.MITIGATED),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STILL_FIRING)
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _both_were_taken_up_by_the_same_incident(),
            _incidents_opened_are(2)
        ))


@pytest.mark.component
def test_an_alert_still_firing_joins_no_incident_it_is_being_settled_from() -> None:
    # Its escalation could not be written, so it reads as still going on. Joined to it
    # again, the alert would be one nobody ever asks after.
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=None),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STILL_FIRING)
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_taken_up_by_an_incident_of(SOME_ALERT),
            _incidents_opened_are(2)
        ))


@pytest.mark.component
def test_a_reminder_of_a_firing_that_was_asked_about_changes_nothing() -> None:
    # The monitor sends the group again as the first rule resolves, naming the same
    # firing of the second. What its rule said of that firing still answers for it.
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STOPPED),
            calling(lambda: _received(SOME_ALERT))
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_said(JoinedAlertOutcome.STOPPED),
            _incidents_opened_are(1)
        ))


@pytest.mark.component
@pytest.mark.parametrize("references", [(A_LATER_FIRING,), (SOME_FIRING, A_LATER_FIRING), ()],
                         ids=["a-newer-firing", "a-newer-firing-beside-the-asked-one",
                              "one-naming-no-firing"])
def test_an_alert_that_came_after_the_asking_is_taken_up_whatever_the_rule_had_said(
        references: tuple[Reference, ...]) -> None:
    since = SOME_ALERT.model_copy(update={"references": references})

    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STOPPED),
            calling(lambda: _received(since))
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_said(JoinedAlertOutcome.FIRED_SINCE_IT_WAS_ASKED),
            _it_was_taken_up_by_an_incident_of(since)
        ))


@pytest.mark.component
def test_an_alert_whose_rule_was_never_asked_is_taken_up_and_says_why() -> None:
    Scenario() \
        .given(incident_id := _an_incident_joined_by(SOME_ALERT,
                                                     ended=IncidentStatus.ESCALATED)) \
        .when(lambda: _settled(incident_id, [], unasked_because=SOME_REASON)) \
        .then(all_of(
            _it_was_said(JoinedAlertOutcome.COULD_NOT_BE_ASKED, because=SOME_REASON),
            _it_was_taken_up_by_an_incident_of(SOME_ALERT)
        ))


@pytest.mark.component
def test_after_a_withdrawal_an_alert_is_left_with_the_person_and_opens_nothing() -> None:
    # Whatever its rule had said before the withdrawal landed: who withdrew it has the
    # failure in hand, and wants Argus off it.
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=None),
            answers := _each_answered(incident_id, JoinedAlertOutcome.STILL_FIRING),
            calling(lambda: _withdrawn(incident_id))
        ) \
        .when(lambda: _settled(incident_id, answers)) \
        .then(all_of(
            _it_was_said(JoinedAlertOutcome.LEFT_WITH_THE_PERSON),
            _the_account_says_as_much(incident_id),
            _incidents_opened_are(1)
        ))


@pytest.mark.component
def test_after_a_withdrawal_no_rule_is_to_be_asked() -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=None),
            calling(lambda: _withdrawn(incident_id))
        ) \
        .when(lambda: _to_ask_after(incident_id)) \
        .then(the_answer_was([]))


@pytest.mark.component
def test_a_reminder_after_a_withdrawal_was_settled_joins_the_withdrawn_incident() -> None:
    # By its firing, as the first rule's reminders do - or the next would open an incident
    # for a failure a person had taken off Argus.
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=None),
            calling(lambda: _withdrawn(incident_id)),
            calling(lambda: _settled(incident_id, []))
        ) \
        .when(lambda: _received(SOME_ALERT)) \
        .then(all_of(
            the_answer_was(incident_id),
            _incidents_opened_are(1)
        ))


@pytest.mark.component
def test_a_withdrawn_incident_is_not_given_the_key_a_joined_alert_pages_under() -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=None),
            calling(lambda: _withdrawn(incident_id)),
            calling(lambda: _settled(incident_id, []))
        ) \
        .when(lambda: _names_of(incident_id, NOTIFICATION_KEY)) \
        .then(the_answer_was([]))


@pytest.mark.component
def test_an_alert_a_newer_argus_wrote_is_left_to_one_that_may_come() -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            calling(lambda: _spoiled("shape = 999"))
        ) \
        .when(attempting(lambda: _settled(incident_id, [], a_newer_argus_may_come=True))) \
        .then(all_of(
            an_error_was_raised(NewerShape),
            _it_is_still_to_ask_after(incident_id)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("spoiled", "may_come"), [("shape = 999", False),
                                                   ("alert_payload = '{}'", True)],
                         ids=["no-newer-argus-came", "nobody-can-read-it"])
def test_an_alert_nobody_reads_is_said_by_its_rule_and_taken_up_by_nothing(
        spoiled: str, *, may_come: bool) -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            calling(lambda: _spoiled(spoiled))
        ) \
        .when(lambda: _settled(incident_id, [], a_newer_argus_may_come=may_come)) \
        .then(all_of(
            _it_was_said_of_the_rule_alone(),
            _the_account_says_as_much(incident_id),
            _incidents_opened_are(1),
            _nothing_is_left_to_ask_after(incident_id)
        ))


@pytest.mark.component
def test_an_alert_settled_once_is_not_settled_again() -> None:
    Scenario() \
        .given(
            incident_id := _an_incident_joined_by(SOME_ALERT, ended=IncidentStatus.MITIGATED),
            calling(lambda: _settled(incident_id, []))
        ) \
        .when(lambda: _settled(incident_id, [])) \
        .then(all_of(
            the_answer_was([]),
            _incidents_opened_are(2)
        ))


def _received(alert: Alert) -> str:
    return start_incident(alert, connect_from_env, events_into_connection)


def _an_incident_joined_by(*joining: Alert, ended: IncidentStatus | None) -> str:
    """An incident the first rule opened and each of `joining` joined, which has `ended`
    since where it is said how."""
    incident_id = _received(THE_FIRST_RULE_S)

    for alert in joining:
        _received(alert)

    if ended is not None:
        with connect_from_env() as conn:
            incidents.transition(conn, incident_id, ended, at=utc_now())
            conn.commit()

    return incident_id


def _withdrawn(incident_id: str) -> None:
    with connect_from_env() as conn:
        incidents.withdraw(conn, incident_id, at=utc_now())
        conn.commit()


def _to_ask_after(incident_id: str) -> list[Any]:
    with connect_from_env() as conn:
        return list(joined_alerts.to_ask_after(conn, incident_id))


def _each_answered(incident_id: str,
                   became: Any,
                   because: str | None = None) -> list[RuleAnswer]:
    """What the rule of every alert there is to ask after says now."""
    return [RuleAnswer(joined, became, because=because) for joined in _to_ask_after(incident_id)]


def _settled(incident_id: str,
             answers: list[RuleAnswer],
             *,
             unasked_because: str | None = None,
             a_newer_argus_may_come: bool = False) -> list[JoinedAlertSettled]:
    with unit_of_work(connect_from_env) as work:
        return joined_alerts.settle(work, incident_id, answers, unasked_because=unasked_because,
                                    a_newer_argus_may_come=a_newer_argus_may_come)


def _spoiled(how: str) -> None:
    with connect_from_env() as conn:
        conn.execute(f"UPDATE joined_alert SET {how}")
        conn.commit()


def _names_of(incident_id: str, kind: str) -> list[str]:
    with connect_from_env() as conn:
        return references.get_values_for(conn, incident_id, kind)


def _it_was_said(became: JoinedAlertOutcome,
                 *,
                 because: str | None = None) -> Assertion[list[JoinedAlertSettled]]:
    def assertion(settled: list[JoinedAlertSettled]) -> bool:
        said = [(each.rule, each.alert_name, each.became, each.because) for each in settled]

        if said != [(SOME_RULE, SOME_NAME, became, because)]:
            raise AssertionError(
                f"Expected the alert of [{SOME_RULE}] to be said to be [{became}] because "
                f"[{because}], got [{said}]."
            )

        return True

    return assertion


def _it_was_said_of_the_rule_alone() -> Assertion[list[JoinedAlertSettled]]:
    def assertion(settled: list[JoinedAlertSettled]) -> bool:
        said = [(each.rule, each.alert_name, each.became, bool(each.because), each.taken_up_by)
                for each in settled]

        if said != [(SOME_RULE, None, JoinedAlertOutcome.COULD_NOT_BE_READ, True, None)]:
            raise AssertionError(
                f"Expected the rule [{SOME_RULE}] to be said to have an alert nobody could "
                f"read, with why, got [{said}]."
            )

        return True

    return assertion


def _the_account_says_as_much(incident_id: str) -> Assertion[list[JoinedAlertSettled]]:
    def assertion(settled: list[JoinedAlertSettled]) -> bool:
        with connect_from_env() as conn:
            told = [event for event in events.get_by_incident(conn, incident_id)
                    if isinstance(event, JoinedAlertSettled)]

        if told != settled:
            raise AssertionError(f"Expected the account to say [{settled}], got [{told}].")

        return True

    return assertion


def _it_was_taken_up_by_an_incident_of(alert: Alert) -> Assertion[list[JoinedAlertSettled]]:
    """That an incident opened for `alert`, whose walk is in line, goes on with it."""
    def assertion(settled: list[JoinedAlertSettled]) -> bool:
        taken_up_by = [each.taken_up_by for each in settled]
        opened: object = "no incident"

        if len(taken_up_by) == 1 and taken_up_by[0] is not None:
            with connect_from_env() as conn:
                incident = incidents.get(conn, taken_up_by[0])
                run = runs.get_run_for_incident(conn, taken_up_by[0])

            opened = (incident.alert if incident is not None else None, run is not None)

        if opened != (alert, True):
            raise AssertionError(f"Expected an incident with its walk in line to take up "
                                 f"[{alert}], got (alert, in line) [{opened}].")

        return True

    return assertion


def _both_were_taken_up_by_the_same_incident() -> Assertion[list[JoinedAlertSettled]]:
    def assertion(settled: list[JoinedAlertSettled]) -> bool:
        taken_up_by = [each.taken_up_by for each in settled]

        if len(taken_up_by) != 2 or None in taken_up_by or len(set(taken_up_by)) != 1:
            raise AssertionError(f"Expected one incident to go on with both alerts, got "
                                 f"[{taken_up_by}].")

        return True

    return assertion


def _incidents_opened_are(count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        with connect_from_env() as conn:
            row = conn.execute("SELECT count(*) FROM incident").fetchone()

        opened = row[0] if row is not None else None

        if opened != count:
            raise AssertionError(f"Expected [{count}] incidents in all, got [{opened}].")

        return True

    return assertion


def _nothing_is_left_to_ask_after(incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        left = _to_ask_after(incident_id)

        if left:
            raise AssertionError(f"Expected no alert left to ask after, got [{left}].")

        return True

    return assertion


def _it_is_still_to_ask_after(incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        left = [each.rule for each in _to_ask_after(incident_id)]

        if left != [SOME_RULE]:
            raise AssertionError(f"Expected the alert of [{SOME_RULE}] left to a later "
                                 f"claim, got [{left}].")

        return True

    return assertion
