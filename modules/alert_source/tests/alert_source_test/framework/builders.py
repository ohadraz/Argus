"""The notifications Grafana sends, in the shape it really uses."""

from __future__ import annotations

from typing import Any, Final

from alert_source.annotations import (
    CLAIM_ANNOTATION,
    KEYS_ARE_SEPARATED_BY,
    ONSET_ANNOTATION,
    STALE_ENTRIES_FOUND_ANNOTATION,
    STALE_ENTRY_KEYS_ANNOTATION,
    SUMMARY_ANNOTATION,
)
from alert_source.grafana import (
    ALERT_NAME_LABEL,
    ALERTS,
    ANNOTATIONS,
    FINGERPRINT,
    GENERATOR_URL,
    GRAFANA_MANAGED,
    GROUP_KEY,
    LABELS,
    SERVICE_LABEL,
    SEVERITY_LABEL,
    STARTS_AT,
    STATUS,
    THE_ALERTING_PATH,
)

# The words of Grafana's webhook the adapter never reads - the receiver a
# notification was sent through, when an alert ended and the zero time Grafana
# writes there while it has not, and its word for an alert still firing, which
# the adapter knows only as "not resolved". Declared here, once, for every
# suite of the adapter's that writes as Grafana does.
RECEIVER: Final = "receiver"
ENDS_AT: Final = "endsAt"
NOT_ENDED: Final = "0001-01-01T00:00:00Z"
FIRING: Final = "firing"

# Where the notifications are said to come from: a Grafana nobody runs.
_A_GRAFANA: Final = "http://grafana.test"


def a_grafana_payload(service: str = "kukibuki",
                      alert_name: str = "HighErrorRate",
                      severity: str | None = "critical",
                      summary: str | None = "Error rate above threshold",
                      onset: str | None = None,
                      claim: str | None = None,
                      stale_entry_keys: tuple[str, ...] | None = None,
                      rule_uid: str | None = None,
                      generator_url: str | None = None,
                      status: str = FIRING,
                      group_key: str | None = None,
                      fingerprint: str | None = None,
                      starts_at: str | None = "2026-08-14T10:15:00Z") -> dict[str, Any]:
    """One alert, firing unless `status` says otherwise, nested the way Grafana nests it.

    The whole envelope rather than the fields Argus wants, because the nesting
    is what the parser exists to undo - a fixture already flattened would test
    the parser against its own output.

    `severity`, `summary` and `starts_at` are present by default, as on every
    alert a rule in the estate raises; `None` leaves each out, for an alert
    that says less.

    `onset` is absent by default, because almost no alert states one: a rule
    that fires on a series is reporting a minute Argus can measure for itself.
    An alert carries one only where the thing that fired it knows something the
    series cannot say - a check reporting what it found long after the writing
    went wrong - which is why it is an annotation of its own rather than
    `startsAt`. Those two differ by a week in the case this exists for.

    `claim` is absent by default for the same reason and with a different
    consequence: a sender that says nothing about what its rule watched is read
    as a threshold rule, which is what the default payload here is. Typed as a
    plain string rather than as `AlarmClaim`, because a value no member spells
    is a case the parser has to answer for and a builder that could only produce
    members could not stage it.

    `stale_entry_keys` writes the keys and their count beside them, as the check
    that finds them does.

    `rule_uid` is the rule that fired, said the one place Grafana says it: in
    the link to the rule, `generatorURL`, in the shape its releases build.
    `generator_url` stages that link verbatim instead, for a shape of its own.
    Both are absent unless asked for, so a sender that names no rule is the
    default.

    `status` is `firing` or `resolved`, and Grafana says it twice - on the
    envelope and on the alert - so both say it here.

    `group_key` is the alert group's key, on the envelope where Grafana puts it.
    Absent unless asked for, since the parser must take an alert without one.

    `fingerprint` is Grafana's identity for the alert, on the alert, and
    `starts_at` the moment this firing of it began; the two together name the
    firing. The fingerprint is absent unless asked for, for the group key's
    reason.
    """
    labels = {ALERT_NAME_LABEL: alert_name, SERVICE_LABEL: service}
    annotations: dict[str, str] = {}

    if severity is not None:
        labels[SEVERITY_LABEL] = severity

    if summary is not None:
        annotations[SUMMARY_ANNOTATION] = summary

    if onset:
        annotations[ONSET_ANNOTATION] = onset

    if claim is not None:
        annotations[CLAIM_ANNOTATION] = claim

    if stale_entry_keys is not None:
        annotations[STALE_ENTRY_KEYS_ANNOTATION] = KEYS_ARE_SEPARATED_BY.join(stale_entry_keys)
        annotations[STALE_ENTRIES_FOUND_ANNOTATION] = str(len(stale_entry_keys))

    alert: dict[str, Any] = {
        STATUS: status,
        LABELS: labels,
        ANNOTATIONS: annotations,
        ENDS_AT: NOT_ENDED
    }

    if starts_at is not None:
        alert[STARTS_AT] = starts_at

    if fingerprint is not None:
        alert[FINGERPRINT] = fingerprint

    if rule_uid is not None:
        alert[GENERATOR_URL] = (
            f"{_A_GRAFANA}{THE_ALERTING_PATH}{GRAFANA_MANAGED}/{rule_uid}/view?orgId=1"
        )

    if generator_url is not None:
        alert[GENERATOR_URL] = generator_url

    payload: dict[str, Any] = {
        RECEIVER: "argus-webhook",
        STATUS: status,
        ALERTS: [alert]
    }

    if group_key is not None:
        payload[GROUP_KEY] = group_key

    return payload
