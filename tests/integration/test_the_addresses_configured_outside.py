"""The addresses somebody outside this repository configured Argus at.

The Slack app, the repository's webhook, the PagerDuty subscription and
Grafana's contact point each post to an address a person typed into that
vendor's console. The name in one is given in `apps.webhooks`, or where its adapter is
chosen, and one misspelt there leaves a live deployment deaf with nothing logged: the
vendor's console alone shows the refusals. So each is written out here, as it is
typed there, rather than built from the root's own names.

Each delivery is signed under the secret its own vendor's settings hold and asks
for nothing, so an answer that it was received says three things at once: the
address is heard, by that vendor's adapter, holding that vendor's secret.
Unsigned, it would be refused whichever secret the adapter held, and by one
holding none.

Across modules because no one module knows an address whole: the root names the
sender, `web_deliveries` the rest of the path, and the adapter what it accepts. Every
adapter is real, and none reaches its vendor for a delivery that asks for nothing.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable
from http import HTTPStatus as HttpStatus
from typing import NamedTuple
from urllib.parse import urlencode

import httpx2
import pytest
from alert_source.grafana import (
    ALERT_NAME_LABEL,
    ALERTS,
    LABELS,
    RESOLVED,
    SERVICE_LABEL,
    SIGNATURE_HEADER,
    STATUS,
    GrafanaAlertSettings,
)
from apps.webhooks import the_app_for
from argus_testkit import Assertion, Scenario, as_handed
from chat_platform import slack_deliveries as slack
from chat_platform.slack import SlackDeliverySettings
from core import utc_now
from fastapi import FastAPI
from fastapi.testclient import TestClient
from oncall_source import pagerduty_webhooks as pagerduty
from oncall_source.pagerduty_settings import PagerDutyDeliverySettings
from postgres import DatabaseSettings
from push_source import github
from push_source.github import GitHubPushSettings
from target_repository import RepositorySettings

# Each vendor's own, so a delivery signed for one is refused by another's adapter.
SLACKS_SECRET = "some-slack-signing-secret"
GITHUBS_SECRET = "some-github-webhook-secret"
PAGERDUTYS_SECRET = "some-pagerduty-webhook-secret"
GRAFANAS_SECRET = "some-grafana-webhook-secret"

# What makes each optional platform one this deployment has. Neither is asked
# anything here.
DONT_CARE_TOKEN = "xoxb-dont-care"
DONT_CARE_KEY = "dont-care-key"


def _the_webhook_app(*, grafanas_secret: str) -> FastAPI:
    """The webhook process's application, as its root builds it, with every platform
    configured and Grafana's secret this one."""
    return the_app_for(
        as_handed(RepositorySettings)(target_repositories=()),
        database=DatabaseSettings(),
        alerts=as_handed(GrafanaAlertSettings)(grafana_webhook_secret=grafanas_secret),
        pushes=as_handed(GitHubPushSettings)(github_webhook_secret=GITHUBS_SECRET),
        oncall=as_handed(PagerDutyDeliverySettings)(pagerduty_api_key=DONT_CARE_KEY,
                                                    pagerduty_webhook_secret=PAGERDUTYS_SECRET),
        chat=as_handed(SlackDeliverySettings)(slack_bot_token=DONT_CARE_TOKEN,
                                              slack_signing_secret=SLACKS_SECRET)
    )


app = _the_webhook_app(grafanas_secret=GRAFANAS_SECRET)


class _Sent(NamedTuple):
    """One delivery, as its vendor sends it."""

    body: bytes
    headers: dict[str, str]


def _a_slack_event() -> _Sent:
    """Slack telling an app its events are being rate limited: an envelope of
    the Events API that is about no message."""
    return _signed_by_slack(json.dumps({slack.TYPE: "app_rate_limited"}).encode(),
                            content_type="application/json")


def _a_slack_interaction() -> _Sent:
    """Somebody closing a dialog: an interaction that presses no button."""
    return _signed_by_slack(
        urlencode({slack.PAYLOAD: json.dumps({slack.TYPE: "view_closed"})}).encode(),
        content_type=slack.FORM_CONTENT_TYPE
    )


def _a_github_ping() -> _Sent:
    """What GitHub sends as a webhook is created: a delivery naming no commit."""
    body = json.dumps({"zen": "Keep it logically awesome."}).encode()

    return _Sent(body, {
        github.SIGNATURE_HEADER: github.SIGNATURE_PREFIX + _digest_of(body, GITHUBS_SECRET)
    })


def _a_pagerduty_ping() -> _Sent:
    """What PagerDuty sends as somebody tests a subscription: about no incident."""
    body = json.dumps({pagerduty.EVENT: {pagerduty.EVENT_TYPE: "pagey.ping"}}).encode()

    return _Sent(body, {
        pagerduty.SIGNATURE_HEADER:
            pagerduty.SIGNATURE_VERSION + _digest_of(body, PAGERDUTYS_SECRET)
    })


def _a_grafana_resolution() -> _Sent:
    """Grafana saying a rule stopped firing, which opens no incident."""
    body = json.dumps({
        STATUS: RESOLVED,
        ALERTS: [{
            STATUS: RESOLVED,
            LABELS: {ALERT_NAME_LABEL: "DontCareAlert", SERVICE_LABEL: "dont-care-service"}
        }]
    }).encode()

    return _Sent(body, {SIGNATURE_HEADER: _digest_of(body, GRAFANAS_SECRET)})


@pytest.mark.component
@pytest.mark.parametrize(("address", "a_delivery", "received"), [
    ("/webhooks/slack/events", _a_slack_event, HttpStatus.OK),
    ("/webhooks/slack/interactions", _a_slack_interaction, HttpStatus.OK),
    ("/webhooks/github/push", _a_github_ping, HttpStatus.ACCEPTED),
    ("/webhooks/oncall", _a_pagerduty_ping, HttpStatus.ACCEPTED),
    ("/webhooks/alerts", _a_grafana_resolution, HttpStatus.ACCEPTED),
    ("/webhooks/alerts/grafana", _a_grafana_resolution, HttpStatus.ACCEPTED)
], ids=["slack-events", "slack-interactions", "github-push", "pagerduty", "alerts-unnamed",
        "alerts-grafana"])
def test_an_address_configured_outside_is_heard_by_its_own_vendor_s_adapter(
    address: str, a_delivery: Callable[[], _Sent], received: HttpStatus
) -> None:
    with TestClient(app) as client:
        Scenario() \
            .given(sent := a_delivery()) \
            .when(lambda: client.post(address, content=sent.body, headers=sent.headers)) \
            .then(_it_was_received(address, received))


@pytest.mark.component
@pytest.mark.parametrize("address", ["/webhooks/alerts", "/webhooks/alerts/grafana"],
                         ids=["unnamed", "grafana"])
def test_an_unsigned_alert_is_refused_where_grafana_s_secret_is_set(address: str) -> None:
    an_unsigned_resolution = _a_grafana_resolution().body

    with TestClient(app) as client:
        Scenario() \
            .when(lambda: client.post(address, content=an_unsigned_resolution)) \
            .then(_it_was_refused_as_unsigned(address))


@pytest.mark.component
@pytest.mark.parametrize("address", ["/webhooks/alerts", "/webhooks/alerts/grafana"],
                         ids=["unnamed", "grafana"])
def test_no_alert_is_heard_where_grafana_s_secret_is_not_set(address: str) -> None:
    # Anybody can post to this process, so with nothing to verify a sender by there is
    # no sender: whoever found the address could open an incident with it.
    no_secret = ""
    an_unsigned_resolution = _a_grafana_resolution().body

    with TestClient(_the_webhook_app(grafanas_secret=no_secret)) as client:
        Scenario() \
            .when(lambda: client.post(address, content=an_unsigned_resolution)) \
            .then(_nobody_was_heard_at(address))


def _signed_by_slack(body: bytes, *, content_type: str) -> _Sent:
    """`body` as Slack sends it now: signed with the moment it was sent at, which
    is believed for a few minutes alone."""
    sent_at = str(int(utc_now().timestamp()))
    signed = f"{slack.SIGNATURE_VERSION}:{sent_at}:".encode() + body

    return _Sent(body, {
        slack.CONTENT_TYPE_HEADER: content_type,
        slack.TIMESTAMP_HEADER: sent_at,
        slack.SIGNATURE_HEADER: f"{slack.SIGNATURE_VERSION}={_digest_of(signed, SLACKS_SECRET)}"
    })


def _digest_of(signed: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def _it_was_refused_as_unsigned(address: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != HttpStatus.UNAUTHORIZED:
            raise AssertionError(
                f"Expected an alert nobody signed to be refused at [{address}] with "
                f"[{HttpStatus.UNAUTHORIZED.value}], got [{response.status_code}]: "
                f"{response.text}"
            )

        return True

    return assertion


def _nobody_was_heard_at(address: str) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != HttpStatus.NOT_FOUND:
            raise AssertionError(
                f"Expected no sender of alerts to be heard at [{address}], answered "
                f"[{HttpStatus.NOT_FOUND.value}], got [{response.status_code}]: "
                f"{response.text}"
            )

        return True

    return assertion


def _it_was_received(address: str, expected: HttpStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected:
            raise AssertionError(
                f"Expected a delivery signed by its vendor to be received at [{address}] "
                f"with [{expected.value}], got [{response.status_code}]: {response.text}"
            )

        return True

    return assertion
