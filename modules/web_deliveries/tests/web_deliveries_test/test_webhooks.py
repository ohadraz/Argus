"""What the webhook application refuses as it is built.

What each route does with what arrives is `component/`'s. These are what
`a_webhook_app` does not start with: a sender of alerts that believes whoever posts,
and a second of what the rest of Argus knows one of, which would be heard and then
lost.
"""

from __future__ import annotations

from unittest.mock import create_autospec

import pytest
from alert_source import AlertSource
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from fastapi import FastAPI
from postgres import DatabaseSettings
from push_source import PushSource
from target_repository import PYTEST_COLLECTS, CodeSearch, SuiteNaming, TargetRepository
from web_deliveries.chat import HeardChat
from web_deliveries.pushes import WatchedRepositories
from web_deliveries.webhooks import a_webhook_app

from web_deliveries_test.framework.platforms import a_chat_platform

SOME_SENDER = "some-sender"
SOME_OTHER_SENDER = "some-other-sender"

DONT_CARE_DATABASE = as_handed(DatabaseSettings)(database_host="dont-care")
DONT_CARE_WATCHED = WatchedRepositories(
    repositories=(TargetRepository(name="dont-care/repository",
                                   deployed_branch="dont-care-branch",
                                   source_paths=(),
                                   suite_naming=SuiteNaming(PYTEST_COLLECTS)),),
    code_search=CodeSearch.BOTH
)


@pytest.mark.unit
def test_a_sender_of_alerts_that_verifies_nothing_is_refused() -> None:
    # Whoever found the address could open an incident with it, and have Argus change a
    # service nothing was wrong with.
    a_sender_believing_everybody = _a_sender_of_alerts(verifies=False)

    Scenario() \
        .when(attempting(lambda: _an_app_hearing(
            alerts={SOME_SENDER: a_sender_believing_everybody}
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"'{SOME_SENDER}'"),
            the_error_mentioned("verified")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("what", "alerts", "pushes", "chat"), [
    ("sender of alerts", [SOME_SENDER, SOME_OTHER_SENDER], [], []),
    ("sender of pushes", [], [SOME_SENDER, SOME_OTHER_SENDER], []),
    ("chat platform", [], [], [SOME_SENDER, SOME_OTHER_SENDER])
], ids=["alerts", "pushes", "chat"])
def test_a_second_of_what_the_rest_of_argus_knows_one_of_is_refused(
    what: str, alerts: list[str], pushes: list[str], chat: list[str]
) -> None:
    # Heard, a person's words on the second platform would be in no thread Argus opened,
    # and answered as received: lost, with nothing to say so. A commit pushed to the
    # second host is one the watched repository's own host has never heard of, which
    # fails every pass of the index. And a second sender's rules would be looked up on
    # the platform of the first.
    Scenario() \
        .when(attempting(lambda: _an_app_hearing(
            alerts={name: _a_sender_of_alerts(verifies=True) for name in alerts},
            pushes={name: create_autospec(PushSource, instance=True) for name in pushes},
            chat={name: a_chat_platform() for name in chat}
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(what),
            the_error_mentioned(f"'{SOME_SENDER}'"),
            the_error_mentioned(f"'{SOME_OTHER_SENDER}'")
        ))


def _an_app_hearing(*,
                    alerts: dict[str, AlertSource] | None = None,
                    pushes: dict[str, PushSource] | None = None,
                    chat: dict[str, HeardChat] | None = None) -> FastAPI:
    return a_webhook_app(database=DONT_CARE_DATABASE,
                         watched=DONT_CARE_WATCHED,
                         alert_sources=alerts or {},
                         push_sources=pushes or {},
                         oncall_platform=None,
                         chat_platforms=chat or {})


def _a_sender_of_alerts(*, verifies: bool) -> AlertSource:
    sender: AlertSource = create_autospec(AlertSource, instance=True, verifies=verifies)

    return sender
