"""Everything the vendors deliver, taken in by a process logged in as its own role.

`argus_webhooks` is granted what its routes do and nothing else, by the column where a
table holds more than they read. The schema's own suite says what it may not do; this
says that what it may is enough. A route that comes to read one column more is refused
by the database alone, so every statement a delivery leads to is run here: an incident
opened, joined while it is open - by its own rule and by another - and joined by its
firing's name, a push recorded and recorded again, a message kept, and an ending from the
thread and from the on-call platform.

Across modules because the grants are `postgres`'s, the statements the incident
record's and the index's, and which of them a delivery leads to `web_deliveries`'s. What a
vendor's delivery says is stood in for, since each adapter's own suite decides that.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from http import HTTPStatus as HttpStatus
from typing import Final
from unittest.mock import create_autospec
from uuid import uuid4

import httpx2
import pytest
from alert_source import AlertSource
from argus_testkit import Assertion, Scenario, all_of, calling
from chat_platform import (
    ChatPlatformDeliveries,
    ChatPlatformReads,
    Delivery,
    Pressed,
    Written,
)
from conversation_contract import Meaning, OfferedEnding, ThreadMessage
from core import utc_now
from core.models import (
    ALERT_FIRING,
    NOTIFICATION_KEY,
    Alert,
    IncidentStatus,
    Reference,
    Urgency,
    a_chat_message,
    a_chat_thread,
)
from fastapi.testclient import TestClient
from incident_events import PersonWrote
from incident_record.repository import conversation, events, incidents, references, runs
from oncall_source import (
    OnCallPlatformDeliveries,
    OnCallPlatformReads,
    ReportedIncident,
    ResolvedByAPerson,
)
from postgres import DatabaseSettings, ProcessRole, connect_from_env, set_logins
from push_source import Pushed, PushSource
from repository_index.records import get as get_index_record
from target_repository import PYTEST_COLLECTS, CodeSearch, SuiteNaming, TargetRepository
from web_deliveries import (
    BRANCH_REF_PREFIX,
    HeardChat,
    HeardOnCall,
    WatchedRepositories,
    a_webhook_app,
)

THE_ROLE: Final = ProcessRole.WEBHOOKS
SOME_PASSWORD: Final = "a password configured for this process"

# The name each sender and platform is registered under, and the addresses that carry
# it.
SOME_SENDER: Final = "some-sender"
ALERTS_WEBHOOK: Final = f"/webhooks/alerts/{SOME_SENDER}"
PUSH_WEBHOOK: Final = f"/webhooks/{SOME_SENDER}/push"
CHAT_WEBHOOK: Final = f"/webhooks/{SOME_SENDER}/events"
ONCALL_WEBHOOK: Final = "/webhooks/oncall"
DONT_CARE_BODY: Final = b"{}"

SOME_REPOSITORY: Final = "some-owner/some-repository"
THE_DEPLOYED_BRANCH: Final = "main"
DONT_CARE_RECIPE: Final = "dont-care"

THE_CHAT_PLATFORM: Final = "Some chat"
THE_ON_CALL_PLATFORM: Final = "Some pager"
SOME_PAGE: Final = "some-page"
SOME_PERSON: Final = "some-person"
SOME_NAME: Final = "Some Person"
SOME_WORDS: Final = "rolled the flag back by hand, we're fine"

SOME_KEY: Final = Reference(source=SOME_SENDER, kind=NOTIFICATION_KEY, value="some-key")
SOME_FIRING: Final = Reference(source=SOME_SENDER, kind=ALERT_FIRING, value="some-firing")
AN_ALERT: Final = Alert(service="some-service", alert_name="SomeAlert", rule="some-rule",
                        references=(SOME_KEY, SOME_FIRING))

# What a person meant, for each ending an offer can make back to them.
THE_MEANING_OF: Final[dict[OfferedEnding, Meaning]] = {
    IncidentStatus.RESOLVED: Meaning.RESOLVE,
    IncidentStatus.WITHDRAWN: Meaning.WITHDRAW
}


@pytest.fixture(autouse=True)
def the_role_let_in(a_clean_database: None) -> Iterator[None]:
    """The process's role, able to log in for the case and shut after it: a role is
    the server's rather than the schema's, so emptying the tables leaves its login."""
    with connect_from_env() as conn:
        set_logins(conn, {THE_ROLE: SOME_PASSWORD})

    yield

    with connect_from_env() as conn:
        set_logins(conn, {THE_ROLE: None})


@pytest.mark.component
def test_an_alert_opens_an_incident_with_its_run_queued() -> None:
    with _the_webhook_process(hearing=AN_ALERT) as client:
        Scenario() \
            .when(lambda: client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.ACCEPTED),
                _a_run_is_queued_for_the_incident_answered()
            ))


@pytest.mark.component
def test_an_alert_of_a_rule_whose_incident_is_open_joins_it() -> None:
    with _the_webhook_process(hearing=AN_ALERT) as client:
        Scenario() \
            .given(the_first := _the_incident_opened_by(client)) \
            .when(lambda: client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(_it_was_answered_with_the_incident(the_first))


@pytest.mark.component
def test_an_alert_of_another_rule_joins_the_open_incident_and_the_next_takes_its_place(
) -> None:
    # Both halves again: the first is kept beside the incident, and the second is written
    # over it, which are two privileges. Critical, so the incident's urgency is written too.
    another_rule_s = Alert(service=AN_ALERT.service, alert_name="AnotherAlert",
                           rule="another-rule", urgency=Urgency.FIRST)

    with _the_webhook_process(hearing=(AN_ALERT, another_rule_s)) as client:
        Scenario() \
            .given(the_first := _the_incident_opened_by(client)) \
            .when(lambda: client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(_it_was_answered_with_the_incident(the_first))


@pytest.mark.component
def test_an_alert_of_a_firing_an_ended_incident_holds_joins_it() -> None:
    # Found by the firing's name rather than by the rule, since no incident of the rule
    # is open: the other of intake's two questions.
    with _the_webhook_process(hearing=AN_ALERT) as client:
        Scenario() \
            .given(the_first := _escalated(_the_incident_opened_by(client))) \
            .when(lambda: client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(_it_was_answered_with_the_incident(the_first))


@pytest.mark.component
def test_an_alert_for_a_service_whose_open_incident_nobody_is_on_opens_one() -> None:
    # Whether a run is left is asked of a table this role otherwise only writes to - for
    # the alert's rule and for its firing, since it carries both.
    with _the_webhook_process(hearing=AN_ALERT) as client:
        Scenario() \
            .given(the_first := _abandoned(_the_incident_opened_by(client))) \
            .when(lambda: client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.ACCEPTED),
                _it_was_answered_with_another_than(the_first),
                _a_run_is_queued_for_the_incident_answered()
            ))


@pytest.mark.component
def test_a_push_is_recorded_and_the_next_one_in_its_place() -> None:
    # The second is the other half of one statement: a row already there is updated,
    # which is a privilege apart from inserting it.
    some_commit, a_later_commit = "a" * 40, "b" * 40

    with _the_webhook_process(told_of=(some_commit, a_later_commit)) as client:
        Scenario() \
            .given(calling(lambda: client.post(PUSH_WEBHOOK, content=DONT_CARE_BODY))) \
            .when(lambda: client.post(PUSH_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.ACCEPTED),
                _the_repository_is_recorded_at(a_later_commit)
            ))


@pytest.mark.component
def test_a_message_in_an_incident_s_thread_is_kept_with_it() -> None:
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _an_incident_named(a_thread)
    written = Written(thread=a_thread, message=a_message, person_id=SOME_PERSON, text=SOME_WORDS)

    with _the_webhook_process(told=written) as client:
        Scenario() \
            .when(lambda: client.post(CHAT_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.OK),
                _the_incident_heard(incident_id, SOME_WORDS)
            ))


@pytest.mark.component
@pytest.mark.parametrize("offered", [IncidentStatus.RESOLVED, IncidentStatus.WITHDRAWN])
def test_an_ending_pressed_in_the_thread_ends_the_incident(offered: OfferedEnding) -> None:
    a_thread, a_message = _a_thread(), _a_message()
    incident_id = _offered(offered, _an_incident_named(a_thread), a_message)
    pressed = Pressed(thread=a_thread, message=a_message, person_id=SOME_PERSON)

    with _the_webhook_process(told=pressed) as client:
        Scenario() \
            .when(lambda: client.post(CHAT_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.OK),
                _the_incident_stands_at(incident_id, offered)
            ))


@pytest.mark.component
def test_a_person_resolving_the_page_resolves_the_incident() -> None:
    incident_id = _an_incident_named(SOME_KEY)

    with _the_webhook_process(paged_under=SOME_KEY.value) as client:
        Scenario() \
            .when(lambda: client.post(ONCALL_WEBHOOK, content=DONT_CARE_BODY)) \
            .then(all_of(
                _it_was_answered(HttpStatus.ACCEPTED),
                _the_incident_stands_at(incident_id, IncidentStatus.RESOLVED)
            ))


def _the_webhook_process(*,
                         hearing: Alert | tuple[Alert, ...] | None = None,
                         told_of: tuple[str, ...] = (),
                         told: Delivery | None = None,
                         paged_under: str = "dont-care") -> TestClient:
    """The webhook application, on a pool logged in as its own role, with
    every sender and platform it hears stood in for: `hearing` is what each delivery of
    alerts says,
    `told_of` the commit each push in turn moved to, `told` what the chat platform says,
    and `paged_under` the key of the page a person resolved."""
    alerts = create_autospec(AlertSource, instance=True)
    alerts.verifies = True
    alerts.parse_delivery.return_value = hearing if isinstance(hearing, tuple) else (hearing,)

    pushes = create_autospec(PushSource, instance=True)
    pushes.parse_delivery.side_effect = [
        Pushed(repository=SOME_REPOSITORY, ref=f"{BRANCH_REF_PREFIX}{THE_DEPLOYED_BRANCH}",
               after=sha)
        for sha in told_of
    ]

    chat = create_autospec(ChatPlatformReads, instance=True)
    chat.name = THE_CHAT_PLATFORM
    chat_deliveries = create_autospec(ChatPlatformDeliveries, instance=True)
    chat_deliveries.parse_delivery.return_value = told

    return TestClient(a_webhook_app(
        database=DatabaseSettings(database_user=THE_ROLE.value, database_password=SOME_PASSWORD),
        watched=WatchedRepositories(
            repositories=(TargetRepository(name=SOME_REPOSITORY,
                                           deployed_branch=THE_DEPLOYED_BRANCH,
                                           source_paths=(),
                                           suite_naming=SuiteNaming(PYTEST_COLLECTS)),),
            code_search=CodeSearch.BOTH
        ),
        alert_sources={SOME_SENDER: alerts},
        push_sources={SOME_SENDER: pushes},
        oncall_platform=_a_platform_whose_page_a_person_resolved(paged_under),
        chat_platforms={SOME_SENDER: HeardChat(deliveries=chat_deliveries, platform=chat)}
    ))


def _a_platform_whose_page_a_person_resolved(key: str) -> HeardOnCall:
    deliveries = create_autospec(OnCallPlatformDeliveries, instance=True)
    deliveries.parse_delivery.return_value = ResolvedByAPerson(platform_incident=SOME_PAGE,
                                                               by=SOME_NAME)
    platform = create_autospec(OnCallPlatformReads, instance=True)
    platform.name = THE_ON_CALL_PLATFORM
    platform.keys_of.return_value = [key]
    platform.resolution_note.return_value = None
    platform.reported_incident.return_value = ReportedIncident(began_at=utc_now(),
                                                               ended_at=utc_now(),
                                                               acknowledgements=[])

    return HeardOnCall(deliveries=deliveries, platform=platform)


def _a_thread() -> Reference:
    return a_chat_thread(THE_CHAT_PLATFORM, "some-channel", str(uuid4()))


def _a_message() -> Reference:
    return a_chat_message(THE_CHAT_PLATFORM, "some-channel", str(uuid4()))


def _the_incident_opened_by(client: TestClient) -> str:
    """The incident an alert was answered with, or the failure of a case that has none
    to ask about."""
    answered = client.post(ALERTS_WEBHOOK, content=DONT_CARE_BODY)

    if answered.status_code != HttpStatus.ACCEPTED:
        raise AssertionError(
            f"Expected the first alert to open an incident, got [{answered.status_code}]: "
            f"{answered.text}"
        )

    return str(answered.json()["incident_id"])


def _an_incident_named(reference: Reference) -> str:
    """An open incident known by `reference`, written as its owner writes it."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, AN_ALERT, {}, at=utc_now())
        references.add(conn, incident_id, [reference])
        conn.commit()

    return incident_id


def _escalated(incident_id: str) -> str:
    with connect_from_env() as conn:
        incidents.transition(conn, incident_id, IncidentStatus.ESCALATED, at=utc_now())
        conn.commit()

    return incident_id


def _abandoned(incident_id: str) -> str:
    """The one incident there is, its run failed and nothing written of its end."""
    with connect_from_env() as conn:
        held = runs.claim(conn, "dont-care-worker", timedelta(minutes=5))

        if held is None:
            raise AssertionError(f"Expected the run of [{incident_id}] to be taken, got none.")

        runs.fail(conn, held, "dont care")
        conn.commit()

    return incident_id


def _offered(ending: OfferedEnding, incident_id: str, message: Reference) -> str:
    """The incident, with `message` written in its thread and `ending` offered back to
    whoever wrote it."""
    with connect_from_env() as conn:
        conversation.write(conn, ThreadMessage(incident_id=incident_id, message=message,
                                               person_id=SOME_PERSON, text=SOME_WORDS,
                                               written_at=utc_now()))
        conn.commit()
        conversation.understood(conn, message, THE_MEANING_OF[ending])
        conversation.named(conn, message, SOME_NAME)
        conversation.offered(conn, message, ending)

    return incident_id


def _it_was_answered(expected: HttpStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected the delivery to be answered with [{expected.value}], got "
                f"[{response.status_code}]: {response.text}"
            )

        return True

    return assertion


def _it_was_answered_with_the_incident(incident_id: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        answered = response.json().get("incident_id")

        if answered != incident_id:
            raise AssertionError(
                f"Expected the alert to join the incident [{incident_id}], got [{answered}]."
            )

        return True

    return assertion


def _it_was_answered_with_another_than(incident_id: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.json().get("incident_id") == incident_id:
            raise AssertionError(
                f"Expected the alert to open an incident other than [{incident_id}], got it."
            )

        return True

    return assertion


def _a_run_is_queued_for_the_incident_answered() -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        incident_id = response.json().get("incident_id")

        with connect_from_env() as conn:
            run = runs.get_run_for_incident(conn, incident_id) if incident_id else None

        if run is None or run.state != runs.RunState.QUEUED:
            raise AssertionError(
                f"Expected a run queued for the incident [{incident_id}], got [{run}]."
            )

        return True

    return assertion


def _the_repository_is_recorded_at(sha: str) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            recorded = get_index_record(conn, SOME_REPOSITORY, DONT_CARE_RECIPE)

        found = recorded.pending_sha if recorded is not None else None

        if found != sha:
            raise AssertionError(
                f"Expected [{SOME_REPOSITORY}] to be recorded at [{sha}], got [{found}]."
            )

        return True

    return assertion


def _the_incident_heard(incident_id: str, text: str) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            recorded = events.get_by_incident(conn, incident_id)

        heard = [event.text for event in recorded if isinstance(event, PersonWrote)]

        if heard != [text]:
            raise AssertionError(
                f"Expected the incident to have heard [{text}] once, got {heard}."
            )

        return True

    return assertion


def _the_incident_stands_at(incident_id: str,
                            expected: IncidentStatus) -> Assertion[httpx2.Response]:
    def assertion(_response: httpx2.Response) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        found = incident.status if incident is not None else None

        if found != expected:
            raise AssertionError(
                f"Expected the incident to stand at [{expected}], got [{found}]."
            )

        return True

    return assertion
