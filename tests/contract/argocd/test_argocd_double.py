"""Whether the Argo CD double still answers in the shapes Argo CD publishes.

The deployment platform's port suite and the suites of both MCP clients ask
`argocd_double`; in every stack the Argo CD routes are the Target Environment's
own. Argo CD runs nowhere free to ask the same question of, so the other half of
this comparison is the schema Argo CD publishes for its API, generated from the
same protobuf its server answers from: each route the double answers, asked of
the double, and the answer held to that route's schema, closed
(`PublishedSchema`). The schema is loose - not one of its objects requires a
field - and the double answers the part of Argo CD Argus reads.

A manifest is a string to Argo CD's schema, and Argus reads Kubernetes' fields
out of it. So each manifest an answer carries - what a revision renders, and a
live resource read or patched - is decoded and held, closed, to the schema
Kubernetes publishes for its kind.

Each schema is read at the version the double's behaviour is read from, so that
the two say the same release.

A refusal is answered under the gateway's one shape for every error, which the
schema publishes as each route's `default`. A server that is not serving is
answered by whatever stands in front of it, not by Argo CD, so it has no
published shape and is not asked.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any, Final, NamedTuple

import httpx2
import pytest
from argocd_double import (
    Application,
    Autoscaler,
    Container,
    Deployed,
    HeldByArgoCd,
    Host,
    Pod,
    ReplicaSet,
    Source,
    serving,
)
from argus_testkit import Assertion, Scenario, calling
from fastapi.testclient import TestClient

from tests.framework.published_schema import PublishedSchema

# Where Argo CD publishes the schema, at the release the double is read from.
THE_SCHEMA: Final = (
    "https://raw.githubusercontent.com/argoproj/argo-cd/v3.6.7/assets/swagger.json"
)

# Where Kubernetes publishes the schema of each API group the double renders,
# at the release its kinds are read from, and the part naming each kind there.
KUBERNETES_SCHEMAS: Final = (
    "https://raw.githubusercontent.com/kubernetes/kubernetes/v1.33.0/api/openapi-spec/v3"
)
THE_KINDS: Final = {
    ("apps/v1", "Deployment"): (f"{KUBERNETES_SCHEMAS}/apis__apps__v1_openapi.json",
                                "io.k8s.api.apps.v1.Deployment"),
    ("apps/v1", "ReplicaSet"): (f"{KUBERNETES_SCHEMAS}/apis__apps__v1_openapi.json",
                                "io.k8s.api.apps.v1.ReplicaSet"),
    ("autoscaling/v2", "HorizontalPodAutoscaler"): (
        f"{KUBERNETES_SCHEMAS}/apis__autoscaling__v2_openapi.json",
        "io.k8s.api.autoscaling.v2.HorizontalPodAutoscaler"
    )
}
A_KUBERNETES_PART: Final = "#/components/schemas/{name}"

# What the schema answers a refusal under, for every route.
EVERY_REFUSAL: Final = "default"

REQUEST_TIMEOUT_SECONDS: Final = 30.0

# The schema's routes, as Argo CD spells them.
APPLICATION: Final = "/api/v1/applications/{name}"
RESOURCE: Final = "/api/v1/applications/{name}/resource"
RESOURCE_ACTION: Final = "/api/v1/applications/{name}/resource/actions/v2"
RESOURCE_TREE: Final = "/api/v1/applications/{applicationName}/resource-tree"
ROLLBACK: Final = "/api/v1/applications/{name}/rollback"
MANIFESTS: Final = "/api/v1/applications/{name}/manifests"

# Argo CD's own words: the one action a Deployment is restarted by, the patch
# types an application's route takes beside the merge patch Argus sends, and
# where an answer carries manifests.
RESTART: Final = "restart"
MERGE_PATCH: Final = "merge"
STRATEGIC_MERGE_PATCH: Final = "strategic"
JSON_PATCH: Final = "json"
RESOURCE_MERGE_PATCH: Final = "application/merge-patch+json"
RENDERED_MANIFESTS: Final = "manifests"
LIVE_MANIFEST: Final = "manifest"

# One application answering every field the double writes: two entries of
# history, each with its own source and initiator, the second still rendering
# an init container; two pods, one on a node with a card and one waiting for a
# node; a Deployment reporting its replicas; the ReplicaSet that owns its pods,
# restarted and held to a card; and an autoscaler.
THE_APPLICATION: Final = "checkout"
THE_NAMESPACE: Final = "production"
A_REPOSITORY: Final = "https://github.com/example/shop"
A_SOURCE_PATH: Final = "deploy"
A_TARGET_REVISION: Final = "main"
AN_OLDER_REVISION: Final = "1111111111111111111111111111111111111111"
THE_RUNNING_REVISION: Final = "2222222222222222222222222222222222222222"
NO_SUCH_REVISION: Final = "3333333333333333333333333333333333333333"
SOMEBODY: Final = "somebody@example.com"
ARGUS: Final = "argus"
THE_START: Final = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
A_WHILE: Final = timedelta(minutes=30)
A_SOURCE: Final = Source(repo_url=A_REPOSITORY, path=A_SOURCE_PATH,
                         target_revision=A_TARGET_REVISION)
THE_FIRST_ENTRY: Final = Deployed(id=1, revision=AN_OLDER_REVISION, deployed_at=THE_START,
                                  source=A_SOURCE, by=SOMEBODY, started_at=THE_START)
THE_RUNNING_ENTRY: Final = Deployed(id=THE_FIRST_ENTRY.id + 1, revision=THE_RUNNING_REVISION,
                                    deployed_at=THE_START + A_WHILE, source=A_SOURCE,
                                    by=SOMEBODY, started_at=THE_START + A_WHILE)
THE_SERVING_CONTAINER: Final = "app"
AN_OLDER_IMAGE: Final = "shop:1"
THE_RUNNING_IMAGE: Final = "shop:2"
THE_MIGRATION: Final = Container("migrate", "shop-migrate:2", init=True)
THE_REPLICAS: Final = 2
A_NODE: Final = "node-a"
A_CARD_LABEL: Final = "nvidia.com/gpu.product"
A_CARD: Final = "NVIDIA-A100"
THE_REPLICA_SET: Final = ReplicaSet(
    f"{THE_APPLICATION}-5d9c7b6f4",
    containers=(THE_MIGRATION, Container(THE_SERVING_CONTAINER, THE_RUNNING_IMAGE)),
    replicas=THE_REPLICAS,
    annotations={"kubectl.kubernetes.io/restartedAt": (THE_START + A_WHILE).isoformat()},
    node_selector={A_CARD_LABEL: A_CARD}
)
A_POD_ON_A_NODE: Final = Pod(f"{THE_APPLICATION}-a", A_NODE, THE_START + A_WHILE,
                             THE_REPLICA_SET.name)
A_POD_WAITING_FOR_ONE: Final = Pod(f"{THE_APPLICATION}-b", None, THE_START + A_WHILE,
                                   THE_REPLICA_SET.name)
THE_AUTOSCALER: Final = Autoscaler(f"{THE_APPLICATION}-cpu", floor=1, ceiling=4)

NO_SUCH_APPLICATION: Final = "no-such-application"
NO_SUCH_HISTORY_ID: Final = THE_RUNNING_ENTRY.id + 1

# The Deployment, its ReplicaSet and the autoscaler, as a resource route selects each.
THE_DEPLOYMENT: Final = {"namespace": THE_NAMESPACE, "resourceName": THE_APPLICATION,
                         "group": "apps", "kind": "Deployment", "version": "v1"}
THE_REPLICA_SET_SELECTED: Final = {**THE_DEPLOYMENT, "resourceName": THE_REPLICA_SET.name,
                                   "kind": "ReplicaSet"}
THE_AUTOSCALER_SELECTED: Final = {"namespace": THE_AUTOSCALER.namespace,
                                  "resourceName": THE_AUTOSCALER.name,
                                  "group": "autoscaling", "kind": "HorizontalPodAutoscaler",
                                  "version": "v2"}

# A merge patch of each, as Argus sends one.
AN_APPLICATION_PATCH: Final = {
    "name": THE_APPLICATION, "patchType": MERGE_PATCH,
    "patch": json.dumps({"metadata": {"annotations": {"argus/held": "true"}}})
}
A_DEPLOYMENT_PATCH: Final = json.dumps({"spec": {"replicas": THE_REPLICAS + 1}})
AN_AUTOSCALER_PATCH: Final = json.dumps({"spec": {"minReplicas": THE_AUTOSCALER.ceiling}})

# A rollback to the first entry, as Argus asks for one.
A_ROLLBACK: Final = {"name": THE_APPLICATION, "id": THE_FIRST_ENTRY.id}

THE_APPLICATION_S: Final = APPLICATION.format(name=THE_APPLICATION)
ITS_RESOURCE: Final = RESOURCE.format(name=THE_APPLICATION)
ITS_ROLLBACK: Final = ROLLBACK.format(name=THE_APPLICATION)
ITS_MANIFESTS: Final = MANIFESTS.format(name=THE_APPLICATION)


class Asking(NamedTuple):
    """The double as a case asks it, and what it holds, for a case to move on."""

    client: TestClient
    held: HeldByArgoCd


@pytest.fixture
def double() -> Iterator[Asking]:
    """A double of its own, asked in-process, holding the one application."""
    held = HeldByArgoCd(
        Application(
            THE_APPLICATION,
            history=(THE_FIRST_ENTRY, THE_RUNNING_ENTRY),
            renderings={
                AN_OLDER_REVISION: (Container(THE_SERVING_CONTAINER, AN_OLDER_IMAGE),),
                THE_RUNNING_REVISION: (THE_MIGRATION,
                                       Container(THE_SERVING_CONTAINER, THE_RUNNING_IMAGE))
            },
            replicas=THE_REPLICAS,
            pods=(A_POD_ON_A_NODE, A_POD_WAITING_FOR_ONE),
            replica_sets=(THE_REPLICA_SET,),
            deployment_status={"replicas": THE_REPLICAS, "updatedReplicas": THE_REPLICAS},
            autoscaler=THE_AUTOSCALER
        ),
        signed_in_as=ARGUS,
        now=THE_START + 2 * A_WHILE,
        hosts=(Host(A_NODE, {A_CARD_LABEL: A_CARD}),)
    )

    with TestClient(serving(held)) as client:
        yield Asking(client, held)


def _nothing_first(double: Asking) -> None:
    return None


def _a_rollback_accepted(double: Asking) -> None:
    double.client.post(ITS_ROLLBACK, json=A_ROLLBACK).raise_for_status()


def _a_rollback_finished(double: Asking) -> None:
    _a_rollback_accepted(double)
    double.held.finished()


@pytest.mark.contract
@pytest.mark.parametrize(("route", "method", "asked", "query", "body", "first"), [
    pytest.param(APPLICATION, "GET", THE_APPLICATION_S, {}, None, _nothing_first,
                 id="the application"),
    pytest.param(APPLICATION, "GET", THE_APPLICATION_S, {}, None, _a_rollback_accepted,
                 id="the application rolling back"),
    pytest.param(APPLICATION, "GET", THE_APPLICATION_S, {}, None, _a_rollback_finished,
                 id="the application rolled back"),
    pytest.param(APPLICATION, "PATCH", THE_APPLICATION_S, {}, AN_APPLICATION_PATCH,
                 _nothing_first, id="a patch of it"),
    pytest.param(RESOURCE, "GET", ITS_RESOURCE, THE_DEPLOYMENT, None, _nothing_first,
                 id="a live Deployment"),
    pytest.param(RESOURCE, "GET", ITS_RESOURCE, THE_REPLICA_SET_SELECTED, None, _nothing_first,
                 id="a live ReplicaSet"),
    pytest.param(RESOURCE, "GET", ITS_RESOURCE, THE_AUTOSCALER_SELECTED, None, _nothing_first,
                 id="a live autoscaler"),
    pytest.param(RESOURCE, "POST", ITS_RESOURCE,
                 {**THE_DEPLOYMENT, "patchType": RESOURCE_MERGE_PATCH}, A_DEPLOYMENT_PATCH,
                 _nothing_first, id="a patch of a Deployment"),
    pytest.param(RESOURCE, "POST", ITS_RESOURCE,
                 {**THE_AUTOSCALER_SELECTED, "patchType": RESOURCE_MERGE_PATCH},
                 AN_AUTOSCALER_PATCH, _nothing_first, id="a patch of an autoscaler"),
    pytest.param(RESOURCE_ACTION, "POST", RESOURCE_ACTION.format(name=THE_APPLICATION), {},
                 {**THE_DEPLOYMENT, "name": THE_APPLICATION, "action": RESTART},
                 _nothing_first, id="a restart"),
    pytest.param(RESOURCE_TREE, "GET", RESOURCE_TREE.format(applicationName=THE_APPLICATION),
                 {}, None, _nothing_first, id="its tree"),
    pytest.param(ROLLBACK, "POST", ITS_ROLLBACK, {}, A_ROLLBACK, _nothing_first,
                 id="a rollback"),
    pytest.param(MANIFESTS, "GET", ITS_MANIFESTS, {}, None, _nothing_first,
                 id="what it renders"),
    pytest.param(MANIFESTS, "GET", ITS_MANIFESTS, {"revision": AN_OLDER_REVISION}, None,
                 _nothing_first, id="what a revision renders")
])
def test_what_the_double_answers_is_in_the_shape_argo_cd_publishes(
    double: Asking, route: str, method: str, asked: str, query: dict[str, str], body: Any,
    first: Callable[[Asking], None]
) -> None:
    Scenario() \
        .given(calling(_the_schema), calling(lambda: first(double))) \
        .when(lambda: double.client.request(method, asked, params=query, json=body)) \
        .then(_it_is_the_published_answer(route, method, httpx2.codes.OK))


@pytest.mark.contract
@pytest.mark.parametrize(("route", "method", "asked", "query", "body", "first", "status"), [
    pytest.param(APPLICATION, "GET", APPLICATION.format(name=NO_SUCH_APPLICATION), {}, None,
                 _nothing_first, httpx2.codes.FORBIDDEN, id="no application"),
    pytest.param(APPLICATION, "PATCH", THE_APPLICATION_S, {},
                 {**AN_APPLICATION_PATCH, "patchType": STRATEGIC_MERGE_PATCH}, _nothing_first,
                 httpx2.codes.BAD_REQUEST, id="a patch of a type it does not take"),
    pytest.param(APPLICATION, "PATCH", THE_APPLICATION_S, {},
                 {**AN_APPLICATION_PATCH, "patchType": JSON_PATCH}, _nothing_first,
                 httpx2.codes.INTERNAL_SERVER_ERROR, id="a merge patch sent as a JSON patch"),
    pytest.param(ROLLBACK, "POST", ITS_ROLLBACK, {},
                 {**A_ROLLBACK, "id": NO_SUCH_HISTORY_ID}, _nothing_first,
                 httpx2.codes.BAD_REQUEST, id="a rollback to no entry"),
    pytest.param(ROLLBACK, "POST", ITS_ROLLBACK, {}, A_ROLLBACK, _a_rollback_accepted,
                 httpx2.codes.BAD_REQUEST, id="a rollback while another runs"),
    pytest.param(MANIFESTS, "GET", ITS_MANIFESTS, {"revision": NO_SUCH_REVISION}, None,
                 _nothing_first, httpx2.codes.INTERNAL_SERVER_ERROR,
                 id="a revision nobody has")
])
def test_what_is_refused_is_refused_in_the_shape_argo_cd_publishes(
    double: Asking, route: str, method: str, asked: str, query: dict[str, str], body: Any,
    first: Callable[[Asking], None], status: int
) -> None:
    Scenario() \
        .given(calling(_the_schema), calling(lambda: first(double))) \
        .when(lambda: double.client.request(method, asked, params=query, json=body)) \
        .then(_it_is_the_published_answer(route, method, status))


@pytest.mark.contract
@pytest.mark.parametrize(("method", "query", "body", "carried_as"), [
    pytest.param("GET", {}, None, RENDERED_MANIFESTS, id="what it renders"),
    pytest.param("GET", {"revision": AN_OLDER_REVISION}, None, RENDERED_MANIFESTS,
                 id="what a revision renders"),
    pytest.param("GET", THE_DEPLOYMENT, None, LIVE_MANIFEST, id="a live Deployment"),
    pytest.param("GET", THE_REPLICA_SET_SELECTED, None, LIVE_MANIFEST, id="a live ReplicaSet"),
    pytest.param("GET", THE_AUTOSCALER_SELECTED, None, LIVE_MANIFEST, id="a live autoscaler"),
    pytest.param("POST", {**THE_DEPLOYMENT, "patchType": RESOURCE_MERGE_PATCH},
                 A_DEPLOYMENT_PATCH, LIVE_MANIFEST, id="a patch of a Deployment"),
    pytest.param("POST", {**THE_AUTOSCALER_SELECTED, "patchType": RESOURCE_MERGE_PATCH},
                 AN_AUTOSCALER_PATCH, LIVE_MANIFEST, id="a patch of an autoscaler")
])
def test_every_manifest_the_double_answers_with_is_in_the_shape_kubernetes_publishes(
    double: Asking, method: str, query: dict[str, str], body: Any, carried_as: str
) -> None:
    asked = ITS_MANIFESTS if carried_as == RENDERED_MANIFESTS else ITS_RESOURCE

    Scenario() \
        .when(lambda: double.client.request(method, asked, params=query, json=body)) \
        .then(_each_manifest_is_the_published_kind(carried_as))


@cache
def _the_schema() -> PublishedSchema:
    """Argo CD's schema, read once a run. Generated from protobuf, so an object
    taking any field says so, and one declaring none is a message with none."""
    return PublishedSchema(
        httpx2.get(THE_SCHEMA, timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status().json(),
        free_form_said_outright=True
    )


@cache
def _a_kubernetes_schema(url: str) -> PublishedSchema:
    """One of Kubernetes' schemas, read once a run."""
    return PublishedSchema(
        httpx2.get(url, timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status().json()
    )


def _it_is_the_published_answer(route: str, method: str, status: int) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        schema = _the_schema()
        responses = schema.document["paths"][route][method.lower()]["responses"]
        published_as = str(status) if status == httpx2.codes.OK else EVERY_REFUSAL

        if answer.status_code != status or published_as not in responses:
            raise AssertionError(
                f"Expected the double to answer {method} {route} with [{status}], published "
                f"as [{published_as}], and it answered [{answer.status_code}]; Argo CD "
                f"publishes {sorted(responses)}."
            )

        apart = schema.where_apart(schema.resolved(responses[published_as])["schema"],
                                   answer.json())

        if apart:
            raise AssertionError(
                f"Expected the double's answer to {method} {route} to be in Argo CD's shape, "
                f"and {'; '.join(apart)}."
            )

        return True

    return assertion


def _each_manifest_is_the_published_kind(carried_as: str) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        carried = answer.raise_for_status().json()[carried_as]
        manifests = [json.loads(one) for one in
                     (carried if carried_as == RENDERED_MANIFESTS else [carried])]

        if not manifests:
            raise AssertionError(
                f"Expected the double's answer to carry a manifest under [{carried_as}], and "
                f"it carries none."
            )

        for manifest in manifests:
            kind = (manifest.get("apiVersion"), manifest.get("kind"))

            if kind not in THE_KINDS:
                raise AssertionError(
                    f"Expected each manifest to be one of the kinds {sorted(THE_KINDS)}, and "
                    f"one is {kind}."
                )

            url, part = THE_KINDS[kind]
            apart = _a_kubernetes_schema(url).where_apart(
                {"$ref": A_KUBERNETES_PART.format(name=part)}, manifest
            )

            if apart:
                raise AssertionError(
                    f"Expected the double's {kind[1]} to be in Kubernetes' shape for it, and "
                    f"{'; '.join(apart)}."
                )

        return True

    return assertion
