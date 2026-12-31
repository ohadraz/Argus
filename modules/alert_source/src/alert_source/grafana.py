"""Grafana as a sender of alerts: its unified-alerting webhook, read into
Argus's own `Alert`, and the only module that knows that webhook's shape."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final
from urllib.parse import urlsplit

from core import UNREADABLE, AdapterSettings, Now, utc_now
from core.models import ALERT_FIRING, NOTIFICATION_KEY, Alert, Reference, Urgency
from pydantic import ValidationError
from signed_delivery import is_the_signature, the_header

from alert_source.annotations import what_the_rule_says
from alert_source.failures import AlertUnreadable, AlertUnverified
from alert_source.port import OnlyResolved

logger = logging.getLogger(__name__)

# Whose names for an incident this parser records.
GRAFANA_SOURCE: Final = "grafana"

# Grafana's words for its webhook, each named for the field that carries it.
# Public because whatever writes a notification as Grafana does - the suites'
# stand-ins - has to spell them as this module reads them, and a spelling
# restated in two places drifts the moment one is corrected.

# On the envelope: the alerts the notification carries, and the key of the
# alert group it is about.
ALERTS: Final = "alerts"
GROUP_KEY: Final = "groupKey"

# On each alert: whether it is firing, its labels and annotations, its identity,
# the moment this firing of it began, and the link to the rule that fired it.
STATUS: Final = "status"
LABELS: Final = "labels"
ANNOTATIONS: Final = "annotations"
FINGERPRINT: Final = "fingerprint"
STARTS_AT: Final = "startsAt"
GENERATOR_URL: Final = "generatorURL"

# How Grafana signs a notification: the header its signature is sent in unless
# the contact point names another, and what it puts between the timestamp and the
# body where it signs both. Its documentation gives the header; that the digest is
# lower-case hex with nothing before it, and the timestamp unix seconds, is its
# source's to say (`http/hmac.go` in `grafana/alerting`).
SIGNATURE_HEADER: Final = "X-Grafana-Alerting-Signature"
TIMESTAMP_SEPARATOR: Final = ":"

# How far a delivery's timestamp may be from now, either way, and still be
# believed: the signature covers the timestamp, so a recorded delivery stays
# correctly signed for ever, and only its age gives a replay away.
_LONGEST_BELIEVED: Final = timedelta(minutes=5)

# What Grafana calls an alert whose rule has stopped firing.
RESOLVED: Final = "resolved"

# The labels an alert is read by. Grafana's labels are the alert's identity.
SERVICE_LABEL: Final = "service"
ALERT_NAME_LABEL: Final = "alertname"
SEVERITY_LABEL: Final = "severity"

# The severities people write on a Grafana rule, by how soon an incident of one is
# walked. A label is free text, so any other word is read as none.
_HOW_URGENT: Final[Mapping[str, Urgency]] = {
    "critical": Urgency.FIRST,
    "warning": Urgency.LAST,
    "info": Urgency.LAST
}

# Where in a link to a rule Grafana puts its uid: after this, past the source
# segment below where there is one.
THE_ALERTING_PATH: Final = "/alerting/"
# The source segment Grafana's releases put before a managed rule's uid.
GRAFANA_MANAGED: Final = "grafana"

# Between the two halves of a firing's name. A character neither a fingerprint
# (hex) nor a timestamp (RFC 3339) carries.
_FIRING_SEPARATOR: Final = "@"


class GrafanaAlertSettings(AdapterSettings):
    """What the process that hears Grafana is told about it: how it signs.

    Both are the contact point's own, set there under its HMAC signature, and
    said here again because a delivery names neither.
    """

    # The secret Grafana signs its notifications with. Empty is a deployment
    # whose Grafana signs nothing, so there is nothing to verify an alert by.
    grafana_webhook_secret: str = ""

    # The header the contact point was told to send its timestamp in, which is
    # what has Grafana sign the timestamp as well as the body - and so what lets
    # a recorded notification be refused once it is old. Empty is a contact point
    # that names none, which is how one starts out.
    grafana_webhook_timestamp_header: str = ""


class GrafanaAlerts:
    """Grafana, as a sender of alerts whoever posts one is believed to be.

    Holds nothing: a delivery is read for what it says and nothing proves who
    said it, so the route it arrives on is the deployment's to keep private.
    Built where the web application is wired, and handed on typed as
    `AlertSource`.
    """

    @property
    def verifies(self) -> bool:
        """`False`: whoever posts is believed."""
        return False

    def parse_delivery(self, body: bytes, headers: Mapping[str, str],
                       /) -> tuple[Alert, ...] | OnlyResolved:
        """What one notification says: for each rule with an alert still firing in
        it for a service, the first of them, or that it carries only resolutions.

        Anything that is not a notification in Grafana's shape - not JSON, not
        an object, alerts that are not a list of objects - is `AlertUnreadable`,
        saying what was wrong as the error that found it, and never what the
        notification held: the words go back to the sender and into the log,
        with whatever caused them. So is an alert missing a field the `Alert`
        needs, unless another can be read: then it is a warning, and the others
        are answered."""
        with _said_as_unreadable():
            payload = json.loads(body)

            if not isinstance(payload, dict):
                raise TypeError(f"a notification is a JSON object, not a {type(payload).__name__}")

            if reports_only_resolutions(payload):
                return OnlyResolved()

            each_rule_s = _the_notification_of_each_rule(payload)

        alerts: list[Alert] = []
        refusals: list[tuple[_FailingRule, AlertUnreadable]] = []

        for failing, notification in each_rule_s.items():
            try:
                with _said_as_unreadable():
                    alerts.append(parse_grafana_alert(notification))
            except AlertUnreadable as refusal:
                refusals.append((failing, refusal))

        if not alerts:
            _, the_first = refusals[0]
            raise the_first

        for failing, refused in refusals:
            logger.warning("a service's alert could not be read, and opens no incident",
                           extra={"service": failing.service, "why": str(refused)})

        return tuple(alerts)


class SignedGrafanaAlerts:
    """Grafana, as a sender of alerts believed once its signature is verified.

    `webhook_secret` is the secret the contact point signs with, and
    `timestamp_header` the header it was told to send its timestamp in, or empty
    where it was told of none. `now` is the moment a timestamp's age is counted
    to: the real clock's, since it is Grafana's that it is compared with.

    Refuses to be built with no secret: a digest under an empty key is one
    anybody can compute, so it would believe everybody while looking as if it
    did not.
    """

    def __init__(self,
                 webhook_secret: str,
                 *,
                 timestamp_header: str = "",
                 now: Now = utc_now) -> None:
        if not webhook_secret:
            raise ValueError("Grafana's signature cannot be verified under an empty secret")

        self._webhook_secret = webhook_secret
        self._timestamp_header = timestamp_header
        self._now = now
        self._alerts = GrafanaAlerts()

    @property
    def verifies(self) -> bool:
        """`True`: a delivery nobody signed under the secret is never read."""
        return True

    def parse_delivery(self, body: bytes, headers: Mapping[str, str],
                       /) -> tuple[Alert, ...] | OnlyResolved:
        """What one notification says, once its signature proves Grafana sent it.

        Verified over the bytes that arrived before any of them is read, so a
        body nobody signed never reaches a parser: `AlertUnverified` for one not
        signed under the secret as it arrived, and, where a timestamp is signed
        too, for one signed more than five minutes from now in either direction.
        A header holding nonsense is a refusal as well, since whoever found the
        address chooses what is in it. A verified notification is read as
        `GrafanaAlerts` reads one."""
        timestamp = (the_header(headers, self._timestamp_header)
                     if self._timestamp_header else None)

        self._verify(body, the_header(headers, SIGNATURE_HEADER), timestamp)

        return self._alerts.parse_delivery(body, headers)

    def _verify(self, body: bytes, signature: str | None, timestamp: str | None) -> None:
        """That these bytes, and the timestamp where one is signed, were signed
        with the secret, not too far from now - or the refusal.

        The signature first, so a timestamp is read as a moment only once
        Grafana is known to have written it.
        """
        signed = (f"{timestamp or ''}{TIMESTAMP_SEPARATOR}".encode() + body
                  if self._timestamp_header else body)
        expected = hmac.new(self._webhook_secret.encode(), signed, hashlib.sha256).hexdigest()

        if not is_the_signature(signature, expected=expected):
            logger.warning("alert signature rejected", extra={"signed": signature is not None})
            raise AlertUnverified(
                "the delivery is not signed with this deployment's webhook secret"
            )

        if self._timestamp_header and not self._is_recent(timestamp):
            logger.warning("alert timestamp rejected", extra={"timestamp": timestamp})
            raise AlertUnverified("the delivery does not say it was signed just now")

    def _is_recent(self, timestamp: str | None) -> bool:
        """Whether unix seconds, as text, are within the longest believed of now."""
        try:
            signed_at = int(timestamp or "")
        except ValueError:
            return False

        return abs(int(self._now().timestamp()) - signed_at) <= _LONGEST_BELIEVED.total_seconds()


@contextmanager
def _said_as_unreadable() -> Iterator[None]:
    """Raises whatever reading a notification found wrong as `AlertUnreadable`,
    in words that quote nothing the notification held."""
    try:
        yield
    # From nothing: logged as the cause, pydantic's error quotes every value
    # it refused.
    except ValidationError as refused:
        raise AlertUnreadable.where_refused(refused) from None
    # Said by its `repr`, this quotes the whole text it could not read.
    except (UnicodeDecodeError, UnicodeEncodeError) as not_text:
        raise AlertUnreadable(
            f"a notification is [{not_text.encoding}] text: {not_text.reason}"
        ) from not_text
    # Alerts that are a string, or a list of strings, are among these: they meet
    # `.get` on something that is no object.
    except UNREADABLE as unreadable:
        raise AlertUnreadable(repr(unreadable)) from unreadable


@dataclass(frozen=True)
class _FailingRule:
    """What one alert of a notification is told from the others by: the service it names,
    and the rule it links to - each `None` where it says none."""

    service: str | None
    rule: str | None


def _the_notification_of_each_rule(
    raw_payload: dict[str, Any]
) -> dict[_FailingRule, dict[str, Any]]:
    """The notification as it would have been sent about each rule alone that has an
    alert firing in it for a service, in the order they first fire.

    By the rule as well as the service: a group holds every rule its labels bring together,
    and the first alert alone would leave the others with nobody told of them. Alerts of a
    service that link to no rule stay together, as nothing tells them apart.

    The same envelope with that rule's alerts for the service, its resolved ones too, so
    each is named by its own firings and by the one key Grafana pages the whole group
    under. An alert naming no service is kept under `None`, to be refused in the words a
    notification of it alone is.
    """
    alerts = raw_payload[ALERTS]
    failing = dict.fromkeys(_what_fails_in(each) for each in alerts
                            if each.get(STATUS) != RESOLVED)

    return {
        rule: {**raw_payload, ALERTS: [each for each in alerts if _what_fails_in(each) == rule]}
        for rule in failing
    }


def _what_fails_in(alert: dict[str, Any]) -> _FailingRule:
    """The service and the rule of one alert. One whose link cannot be read is told by the
    link as it stands: it is then refused by itself, when it is read, and no other is."""
    link = alert.get(GENERATOR_URL)

    try:
        rule = _the_rule_linked_from(link)
    except UNREADABLE:
        rule = repr(link)

    return _FailingRule(service=(alert.get(LABELS) or {}).get(SERVICE_LABEL), rule=rule)


def _how_urgent(severity: str | None) -> Urgency:
    return _HOW_URGENT.get((severity or "").strip().lower(), Urgency.UNSAID)


def parse_grafana_alert(raw_payload: dict[str, Any]) -> Alert:
    """Deterministic parser for Grafana's unified-alerting webhook format -
    plain field mapping, no LLM call (spec §25 tracks generic, LLM-based
    ingestion as one more sender behind the same port).

    Reads a notification about one rule and one service: the first of its alerts still
    firing, named by every firing the notification carries."""
    alerts = raw_payload[ALERTS]
    # The first alert still firing. A notification carries every alert of its
    # group, a resolved one can come first, and a resolution never starts an
    # incident.
    firing = [each for each in alerts if each.get(STATUS) != RESOLVED]
    alert = firing[0] if firing else alerts[0]
    labels = alert[LABELS]
    said = what_the_rule_says(alert.get(ANNOTATIONS, {}))

    return Alert(
        service=labels[SERVICE_LABEL],
        alert_name=labels[ALERT_NAME_LABEL],
        severity=labels.get(SEVERITY_LABEL),
        urgency=_how_urgent(labels.get(SEVERITY_LABEL)),
        started_at=alert.get(STARTS_AT),
        # The link to the rule, which is the only place the webhook names it:
        # Grafana's payload has no field for the rule that fired.
        rule=_the_rule_linked_from(alert.get(GENERATOR_URL)),
        references=(*_the_names_grafana_pages_with(raw_payload.get(GROUP_KEY)),
                    *_the_firings_in(alerts)),
        summary=said.summary,
        stated_onset=said.stated_onset,
        claim=said.claim,
        stale_entry_keys=said.stale_entry_keys,
        stale_entries_found=said.stale_entries_found
    )


def reports_only_resolutions(raw_payload: dict[str, Any]) -> bool:
    """Whether a webhook says only that rules stopped firing.

    Grafana sends one when a rule resolves. It is never the start of an
    incident, and whether a rule has stopped firing is read from the rule.

    One carrying no alerts at all answers the same way - nothing in it is
    firing - though Grafana never sends one, so it is said.
    """
    alerts = raw_payload.get(ALERTS, [])

    if not alerts:
        logger.warning("notification carried no alerts")

    return all(alert.get(STATUS) == RESOLVED for alert in alerts)


def _the_rule_linked_from(generator_url: str | None) -> str | None:
    """The rule uid in a link to a Grafana-managed rule, or `None`.

    The uid is the segment after `/alerting/`, past the `grafana/` that names
    the rule's source where the link carries one: Grafana's releases build
    `.../alerting/grafana/<uid>/view`, and its documentation shows
    `.../alerting/<uid>/edit`. Whatever follows the uid is not read. A link with
    no `/alerting/` in it names no rule this can read.

    Raises `ValueError` for one that is no link, naming the field alone: Python's
    own words for it quote the address.
    """
    if not generator_url:
        return None

    try:
        path = urlsplit(generator_url).path
    except ValueError:
        raise ValueError(f"[{GENERATOR_URL}] is not a link") from None

    _, found, rest = path.partition(THE_ALERTING_PATH)
    segments = [segment for segment in rest.split("/") if segment]

    if segments[:1] == [GRAFANA_MANAGED]:
        segments = segments[1:]

    return segments[0] if found and segments else None


def _the_names_grafana_pages_with(group_key: str | None) -> tuple[Reference, ...]:
    """What Grafana will call this incident to a paging tool, or nothing.

    The SHA-256 of the group's key, in hex - Grafana's own `Key.Hash()`, which
    every integration it pages through is sent "as integrations may have
    maximum length requirements". Recorded as the hash rather than the key
    because the hash is what a paging tool hands back: observed against a real
    Grafana, whose PagerDuty incident carried exactly this as its alert key.

    Nothing without a group key: a sender shaped like Grafana without being it
    pages no tool with one.
    """
    if not group_key:
        return ()

    return (Reference(
        source=GRAFANA_SOURCE,
        kind=NOTIFICATION_KEY,
        value=hashlib.sha256(group_key.encode()).hexdigest()
    ),)


def _the_firings_in(alerts: list[dict[str, Any]]) -> tuple[Reference, ...]:
    """Every firing the notification carries, as the names a later
    notification about the same alerts will carry again.

    A firing is an alert's fingerprint - Grafana's identity for it, a hash of
    its labels - and the moment this firing of it started. The group key
    cannot tell one firing from the next, because every firing of the group
    pages under it; this pair can, and Grafana repeats it on every reminder
    while the alert is still firing, in whatever order it lists the group's
    alerts. Resolved alerts are named too: each is still a firing the incident
    knew.

    Spelled as Grafana sent both halves, never normalised, because it is
    matched against what Grafana sends next. An alert with no fingerprint
    names no firing: a start alone is shared by every alert that began in the
    same second.
    """
    return tuple(
        Reference(
            source=GRAFANA_SOURCE,
            kind=ALERT_FIRING,
            value=f"{alert[FINGERPRINT]}{_FIRING_SEPARATOR}{alert.get(STARTS_AT, '')}"
        )
        for alert in alerts
        if alert.get(FINGERPRINT)
    )
