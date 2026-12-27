"""Whom each process believes an alert from.

What an adapter makes of a delivery is `alert_source`'s, and tested there. That the
webhook process hears a signed alert at the address somebody configured is asked of its
whole application, in `tests/integration/test_the_addresses_configured_outside.py`.
"""

from __future__ import annotations

import logging

import pytest
from alert_source import AlertSource
from apps.adapters.alerts import (
    HEARD_AT,
    AlertDeliverySettings,
    the_signed_alert_senders,
    the_unsigned_alert_senders,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    one_record_was_logged,
    the_answer_was,
)

NO_SECRET = ""


@pytest.mark.unit
def test_a_deployment_holding_a_secret_hears_a_sender_it_verifies() -> None:
    Scenario() \
        .given(settings := as_handed(AlertDeliverySettings)(
            grafana_webhook_secret="some-grafana-webhook-secret"
        )) \
        .when(lambda: the_signed_alert_senders(settings)) \
        .then(_the_one_sender_heard(verifies=True))


@pytest.mark.unit
def test_a_deployment_holding_no_secret_hears_nobody_there_and_the_log_says_so(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Anybody can post to that address, so without a secret there is nobody to believe.
    # The vendor's console alone would otherwise show that its alerts open nothing.
    a_deployment_without_one = as_handed(AlertDeliverySettings)(grafana_webhook_secret=NO_SECRET)

    with caplog.at_level(logging.WARNING, logger="apps.adapters.alerts"):
        Scenario() \
            .when(lambda: the_signed_alert_senders(a_deployment_without_one)) \
            .then(all_of(
                the_answer_was({}),
                one_record_was_logged(
                    caplog, "apps.adapters.alerts", logging.WARNING,
                    "the webhooks hear no alert: GRAFANA_WEBHOOK_SECRET is empty"
                )
            ))


@pytest.mark.unit
def test_the_process_inside_the_network_believes_whoever_posts_to_it() -> None:
    # The Target Service's own monitoring signs nothing.
    Scenario() \
        .when(the_unsigned_alert_senders) \
        .then(_the_one_sender_heard(verifies=False))


def _the_one_sender_heard(*, verifies: bool) -> Assertion[dict[str, AlertSource]]:
    def assertion(senders: dict[str, AlertSource]) -> bool:
        found = {name: sender.verifies for name, sender in senders.items()}

        if found != {HEARD_AT: verifies}:
            raise AssertionError(
                f"Expected one sender, and whether it verifies, to be "
                f"[{ {HEARD_AT: verifies} }], got [{found}]."
            )

        return True

    return assertion
