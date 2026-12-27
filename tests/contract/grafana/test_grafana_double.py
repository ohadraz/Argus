"""Whether the Grafana double still answers in the shapes Grafana publishes.

The alerting platform's suite asks `grafana_double` about every rule, and a rule
that has stopped firing is what a mitigation is judged by. There is no Grafana
here to ask the same question of, so the other half of this comparison is the
schema Grafana publishes for its API, read where it publishes it: each of the
four reads the double answers, held to that read's schema, closed
(`PublishedSchema`).

One of the four has no route in the schema. The rules API is Prometheus's own,
and Grafana publishes the shape it answers in (`RuleResponse`) and no path to it
- so the answer is held here, and the address it is asked at is not.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from functools import cache
from typing import Any, Final

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, calling, the_answer_was
from fastapi.testclient import TestClient
from grafana_double import (
    FIRING,
    GT,
    HEALTHY,
    INACTIVE,
    NO_DATA,
    Instance,
    Rule,
    Threshold,
    serving,
)

from tests.framework.published_schema import PublishedSchema

# Where Grafana publishes the schema, and the branch it publishes from: a change
# Grafana makes is a change this has to see.
THE_SCHEMA: Final = (
    "https://raw.githubusercontent.com/grafana/grafana/main/public/openapi3.json"
)

REQUEST_TIMEOUT_SECONDS: Final = 30.0

# The fields Grafana's schema requires and Grafana leaves out: since when a rule
# has been firing, while it is not, and its annotations, where it has none. The
# schema is generated from the code, and the code writes each only when it is set
# (`omitempty` and `omitzero` on `AlertingRule`,
# pkg/services/ngalert/api/tooling/definitions/prom.go).
WHERE_GRAFANA_LEAVES_OUT: Final = frozenset({
    ("AlertingRule", "activeAt"),
    ("AlertingRule", "annotations")
})

# The schema's routes, as Grafana spells them, all under one prefix the schema
# names as its server.
UNDER: Final = "/api"
DEFINITION: Final = "/v1/provisioning/alert-rules/{UID}"
GROUP: Final = "/v1/provisioning/folder/{FolderUID}/rule-groups/{Group}"
DASHBOARD: Final = "/dashboards/uid/{uid}"

# Where a rule stands, and the published shape of the answer.
STANDING: Final = "/api/prometheus/grafana/api/v1/rules"
STANDING_SHAPE: Final = "#/components/schemas/RuleResponse"

# Four rules between them answering every way the double says one: firing, over a
# line and drawn in a unit, and setting when a missing series is dropped; normal, with
# no series and no panel, and leaving that to Grafana; one whose last evaluation found
# nothing; and one watching several services, an instance for each and one that names
# none.
A_FIRING_RULE: Final = Rule(uid="a-firing-rule",
                            expr="avg(rate(some_errors_total[1m]))",
                            threshold=Threshold(GT, params=(0.05,)),
                            range_seconds=300,
                            interval_seconds=60,
                            for_seconds=90,
                            keep_firing_for_seconds=120,
                            state=FIRING,
                            health=HEALTHY,
                            last_evaluation=datetime(2026, 12, 1, 10, 0, 15, 417000, tzinfo=UTC),
                            active_at=datetime(2026, 12, 1, 9, 50, tzinfo=UTC),
                            unit="percentunit",
                            missing_series_evals_to_resolve=5)
A_NORMAL_RULE: Final = replace(A_FIRING_RULE, uid="a-normal-rule", expr=None, threshold=None,
                               state=INACTIVE, active_at=None, unit=None,
                               missing_series_evals_to_resolve=None)
A_RULE_THAT_FOUND_NOTHING: Final = replace(A_NORMAL_RULE, uid="a-rule-that-found-nothing",
                                           health=NO_DATA)
A_RULE_OF_SEVERAL_SERVICES: Final = replace(
    A_FIRING_RULE, uid="a-rule-of-several-services",
    instances=(Instance("some-service", "Alerting"), Instance("some-other-service", "Normal"),
               Instance(None, "Normal (NoData)"))
)

WHAT_GRAFANA_MAY_LEAVE_OUT: Final = frozenset(field for _, field in WHERE_GRAFANA_LEAVES_OUT)

EVERY_RULE: Final = pytest.mark.parametrize("rule", [
    pytest.param(A_FIRING_RULE, id="firing"),
    pytest.param(A_NORMAL_RULE, id="normal"),
    pytest.param(A_RULE_THAT_FOUND_NOTHING, id="found nothing"),
    pytest.param(A_RULE_OF_SEVERAL_SERVICES, id="of several services")
])


@pytest.fixture
def double() -> Iterator[TestClient]:
    """The double, asked in-process, holding the four rules."""
    with TestClient(serving([A_FIRING_RULE, A_NORMAL_RULE, A_RULE_THAT_FOUND_NOTHING,
                             A_RULE_OF_SEVERAL_SERVICES])) as client:
        yield client


@pytest.mark.contract
@EVERY_RULE
def test_a_rule_s_definition_is_in_the_shape_grafana_publishes(double: TestClient,
                                                               rule: Rule) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(UNDER + DEFINITION.format(UID=rule.uid))) \
        .then(_it_is_the_published_answer(DEFINITION, httpx2.codes.OK))


@pytest.mark.contract
@EVERY_RULE
def test_a_rule_s_group_is_in_the_shape_grafana_publishes(double: TestClient,
                                                          rule: Rule) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(UNDER + GROUP.format(FolderUID=rule.folder,
                                                      Group=rule.group))) \
        .then(_it_is_the_published_answer(GROUP, httpx2.codes.OK))


@pytest.mark.contract
@EVERY_RULE
def test_where_a_rule_stands_is_in_the_shape_grafana_publishes(double: TestClient,
                                                               rule: Rule) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(STANDING, params={"rule_uid": rule.uid})) \
        .then(_it_lists_the_rule_in_the_published_shape(rule))


# What the schema cannot hold the double to, since Grafana does not hold to the
# schema there: the two fields are said where there is something to say.
@pytest.mark.contract
@pytest.mark.parametrize(("rule", "said"), [
    pytest.param(A_FIRING_RULE, WHAT_GRAFANA_MAY_LEAVE_OUT, id="firing, on a panel"),
    pytest.param(A_NORMAL_RULE, frozenset(), id="normal, on none")
])
def test_where_a_rule_stands_leaves_out_only_what_there_is_nothing_to_say_of(
    double: TestClient, rule: Rule, said: frozenset[str]
) -> None:
    Scenario() \
        .when(lambda: _the_entry_of(double.get(STANDING, params={"rule_uid": rule.uid})).keys()
              & WHAT_GRAFANA_MAY_LEAVE_OUT) \
        .then(the_answer_was(set(said)))


@pytest.mark.contract
@pytest.mark.parametrize(("dashboard", "status"), [
    pytest.param(A_FIRING_RULE.dashboard, httpx2.codes.OK, id="held"),
    pytest.param("no-such-dashboard", httpx2.codes.NOT_FOUND, id="not held")
])
def test_a_dashboard_is_answered_in_the_shape_grafana_publishes(
    double: TestClient, dashboard: str, status: int
) -> None:
    Scenario() \
        .given(calling(_the_schema)) \
        .when(lambda: double.get(UNDER + DASHBOARD.format(uid=dashboard))) \
        .then(_it_is_the_published_answer(DASHBOARD, status))


@cache
def _the_schema() -> PublishedSchema:
    """Grafana's schema, read once a run, with what its source adds."""
    return PublishedSchema(
        httpx2.get(THE_SCHEMA, timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status().json(),
        left_out_where=WHERE_GRAFANA_LEAVES_OUT
    )


def _the_entry_of(answer: Any) -> dict[str, Any]:
    """The one rule listed in the rules API's answer."""
    [group] = answer.json()["data"]["groups"]
    [entry] = group["rules"]

    return dict(entry)


def _it_is_the_published_answer(route: str, status: int) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        schema = _the_schema()
        responses = schema.document["paths"][route]["get"]["responses"]

        if answer.status_code != status or str(int(status)) not in responses:
            raise AssertionError(
                f"Expected the double to answer {route} with [{int(status)}], which Grafana "
                f"publishes for it, and it answered [{answer.status_code}]; Grafana publishes "
                f"{sorted(responses)}."
            )

        published = schema.resolved(responses[str(int(status))])["content"]["application/json"]

        return _is_in_shape(published["schema"], answer.json(), route)

    return assertion


def _it_lists_the_rule_in_the_published_shape(rule: Rule) -> Assertion[Any]:
    """The answer is Grafana's, and the rule is in it: an answer listing no group
    is in the shape too."""
    def assertion(answer: Any) -> bool:
        document = answer.json()
        listed = [entry["uid"] for group in document["data"]["groups"]
                  for entry in group["rules"]]

        if listed != [rule.uid]:
            raise AssertionError(f"Expected [{rule.uid}] alone to be listed, got {listed}")

        return _is_in_shape({"$ref": STANDING_SHAPE}, document, STANDING)

    return assertion


def _is_in_shape(published: Mapping[str, Any], document: Any, route: str) -> bool:
    apart = _the_schema().where_apart(published, document)

    if apart:
        raise AssertionError(
            f"Expected the double's answer to {route} to be in Grafana's shape, and "
            f"{'; '.join(apart)}."
        )

    return True
