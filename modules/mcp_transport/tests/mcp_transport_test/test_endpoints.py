"""What a tier's endpoint carries: where it is, and how long a caller waits.

How long a caller waits is bounded, and the bound is asked from both sides: a
wait of nothing is refused, and the shortest wait above it is kept as it was
given. Read from what a case hands over alone, never from the environment the
suite runs in or a developer's `.env`, either of which could hold a value for a
field the case does not name.
"""
from __future__ import annotations

import math
from datetime import timedelta

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import DeclaredSettings
from mcp_transport import ReadMcpEndpoint, WriteMcpEndpoint
from mitigation_contract import A_CHANGE_TAKES_AT_MOST
from pydantic import BaseModel, ValidationError

# Each tier's bound on the wait as its endpoint declares it, mirrored rather
# than read off the field: where the line is drawn is the claim.
THE_READ_WAIT_FLOOR = 0.0  # read_mcp_answered_within_seconds: gt
THE_WRITE_WAIT_FLOOR = 0.0  # write_mcp_answered_within_seconds: gt


@pytest.mark.unit
@pytest.mark.parametrize(("an_endpoint", "its_fields"), [
    pytest.param(ReadMcpEndpoint,
                 {"read_mcp_host", "read_mcp_port", "read_mcp_answered_within_seconds"},
                 id="the-read-tier-s"),
    pytest.param(WriteMcpEndpoint,
                 {"write_mcp_host", "write_mcp_port", "write_mcp_answered_within_seconds"},
                 id="the-write-tier-s")
])
def test_an_endpoint_carries_only_where_its_tier_is_and_how_long_it_answers_within(
        an_endpoint: type[BaseModel], its_fields: set[str]) -> None:
    # A process that reaches a tier does not name a credential - not because
    # the environment withheld it, but because the type has no field to put it
    # in. What it does carry is where the tier is and how long a caller waits
    # for its answers.
    Scenario() \
        .given(
            an_endpoint
        ) \
        .when(
            lambda: an_endpoint.model_construct()
        ) \
        .then(
            _it_carries_exactly(its_fields)
        )


@pytest.mark.unit
def test_the_read_tier_is_reached_at_the_url_its_host_and_port_compose() -> None:
    # The server binds the host and port and the client dials the URL: both
    # sides of one fact, so the one is composed from the other.
    Scenario() \
        .given(
            some_host := "some-host",
            some_port := 8123
        ) \
        .when(
            lambda: as_handed(ReadMcpEndpoint)(read_mcp_host=some_host, read_mcp_port=some_port
                                               ).read_mcp_url
        ) \
        .then(
            the_answer_was(f"http://{some_host}:{some_port}")
        )


@pytest.mark.unit
def test_the_write_tier_is_reached_at_the_url_its_host_and_port_compose() -> None:
    # The same fact for the other tier, which has an address of its own.
    Scenario() \
        .given(
            some_host := "some-host",
            some_port := 8124
        ) \
        .when(
            lambda: as_handed(WriteMcpEndpoint)(write_mcp_host=some_host, write_mcp_port=some_port
                                                ).write_mcp_url
        ) \
        .then(
            the_answer_was(f"http://{some_host}:{some_port}")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("an_endpoint", "field", "beyond_its_bound"), [
    # A caller that waits no time for an answer takes every call to be lost
    # the moment it is sent.
    pytest.param(as_handed(ReadMcpEndpoint), "read_mcp_answered_within_seconds",
                 THE_READ_WAIT_FLOOR, id="the-read-tier-s"),
    pytest.param(as_handed(WriteMcpEndpoint), "write_mcp_answered_within_seconds",
                 THE_WRITE_WAIT_FLOOR, id="the-write-tier-s")
])
def test_a_wait_of_nothing_for_a_tier_s_answer_is_refused(
        an_endpoint: type[DeclaredSettings], field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: an_endpoint.model_validate({field: beyond_its_bound})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned(field)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("an_endpoint", "field", "at_its_edge"), [
    pytest.param(as_handed(ReadMcpEndpoint), "read_mcp_answered_within_seconds",
                 math.nextafter(THE_READ_WAIT_FLOOR, math.inf), id="the-read-tier-s"),
    pytest.param(as_handed(WriteMcpEndpoint), "write_mcp_answered_within_seconds",
                 math.nextafter(THE_WRITE_WAIT_FLOOR, math.inf), id="the-write-tier-s")
])
def test_the_shortest_wait_for_a_tier_s_answer_is_kept(
        an_endpoint: type[DeclaredSettings], field: str, at_its_edge: float) -> None:
    # The boundary the refusal above is drawn at, from the side a deployment
    # may choose: the nearest value above it. What is pinned is that the value
    # survived the validator rather than being quietly adjusted into range.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: an_endpoint.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


@pytest.mark.unit
def test_a_client_waits_for_the_write_tier_longer_than_a_change_may_take() -> None:
    # Given up on sooner, a restart that is still being made is handed to a person as
    # one whose answer was lost.
    Scenario() \
        .when(
            lambda: as_handed(WriteMcpEndpoint)().write_mcp_answered_within_seconds
        ) \
        .then(
            _it_is_longer_than(A_CHANGE_TAKES_AT_MOST)
        )


def _it_is_longer_than(a_change: timedelta) -> Assertion[float]:
    def assertion(waits_seconds: float) -> bool:
        if waits_seconds <= a_change.total_seconds():
            raise AssertionError(
                f"Expected a client to wait longer than the [{a_change.total_seconds()}] "
                f"seconds a change may take, and it waits [{waits_seconds}]."
            )

        return True

    return assertion


def _it_carries_exactly(field_names: set[str]) -> Assertion[BaseModel]:
    """That the endpoint declares these fields and no others.

    Asserted as a whole set rather than field by field, because the claim is
    about what a caller cannot reach: an endpoint that grew an extra field would
    pass every check written about the ones it was supposed to have.
    """
    def carries_exactly(endpoint: BaseModel) -> bool:
        carried = set(type(endpoint).model_fields)
        if carried != field_names:
            raise AssertionError(
                f"Expected the endpoint to carry exactly {sorted(field_names)}, "
                f"and it carries {sorted(carried)}."
            )

        return True

    return carries_exactly


def _it_kept(field: str, expected: float) -> Assertion[DeclaredSettings]:
    """That the wait came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(endpoint: DeclaredSettings) -> bool:
        actual = getattr(endpoint, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept
