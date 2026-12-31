from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import as_handed
from argus_testkit.assertions import Assertion
from argus_testkit.scenario import Scenario, attempting
from core import to_iso
from core.replay import Receipts
from evidence_contract import READ_TIER_CONTRACT, Window
from mcp.types import Tool
from mcp_transport import Asking, McpClient, ReadMcpEndpoint
from read_mcp_client import ReadTier, read_mcp

from read_mcp_client_test.framework.assertions import the_tools_offered_are

SOME_BRANCH = "main"


SOME_REVISION = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"


# Where a read tier is, waiting for its answers a bound that is not the one the
# settings default to - so a client built waiting it waited for what its
# endpoint said, and not for a figure of its own.
SOME_ANSWER_BOUND = 90.0
DONT_CARE_HOST = "dont-care-host"
DONT_CARE_PORT = 8199
AN_ENDPOINT_WAITING_SOME_BOUND = as_handed(ReadMcpEndpoint)(
    read_mcp_host=DONT_CARE_HOST,
    read_mcp_port=DONT_CARE_PORT,
    read_mcp_answered_within_seconds=SOME_ANSWER_BOUND
)


# What every read is asked about, where nothing in a case reads it.
DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_RULE = "dont-care-rule"
DONT_CARE_TEXT = "dont care"
DONT_CARE_PATH = "src/dont_care.py"

SOME_MOMENT = datetime(2026, 8, 20, 11, 45, tzinfo=UTC)
SOME_WINDOW = Window(start=SOME_MOMENT - timedelta(minutes=30), end=SOME_MOMENT)

# Every read of a repository, asked about a service: which repository holds it is the
# server's to look up, so the service has to reach it.
SOME_SERVICE = "payments"
EVERY_READ_OF_A_REPOSITORY = [
    pytest.param(lambda read: read.branch_contains_revision(SOME_BRANCH, SOME_REVISION,
                                                            service=SOME_SERVICE),
                 id="branch-contains-revision"),
    pytest.param(lambda read: read.get_branch_head(SOME_BRANCH, service=SOME_SERVICE),
                 id="branch-head"),
    pytest.param(lambda read: read.search_repository(DONT_CARE_TEXT, SOME_BRANCH,
                                                     service=SOME_SERVICE),
                 id="search-repository"),
    pytest.param(lambda read: read.get_repository_index_freshness(SOME_BRANCH,
                                                                  service=SOME_SERVICE),
                 id="index-freshness"),
    pytest.param(lambda read: read.search_repository_by_meaning(DONT_CARE_TEXT, SOME_BRANCH,
                                                                service=SOME_SERVICE),
                 id="search-by-meaning"),
    pytest.param(lambda read: read.get_code_outside_the_patch({DONT_CARE_PATH: DONT_CARE_TEXT},
                                                              SOME_BRANCH,
                                                              service=SOME_SERVICE),
                 id="code-outside-the-patch"),
    pytest.param(lambda read: read.list_repository_files(SOME_BRANCH, service=SOME_SERVICE),
                 id="list-files"),
    pytest.param(lambda read: read.read_repository_file(DONT_CARE_PATH, SOME_BRANCH,
                                                        service=SOME_SERVICE),
                 id="read-file")
]

# Every read of what a service did, asked about one: whose log and whose
# metrics are whose is each source's to know, so the service has to reach it.
EVERY_READ_OF_WHAT_A_SERVICE_DID = [
    pytest.param(lambda read: read.get_log_lines(service=SOME_SERVICE, window=SOME_WINDOW),
                 id="log-lines"),
    pytest.param(lambda read: read.get_metrics_summary(service=SOME_SERVICE),
                 id="metrics-summary"),
    pytest.param(lambda read: read.get_alert_rule(DONT_CARE_RULE, service=SOME_SERVICE),
                 id="alert-rule")
]

# Every read the read tier serves, asked as a caller asks it.
EVERY_READ = [
    *EVERY_READ_OF_WHAT_A_SERVICE_DID,
    pytest.param(lambda read: read.get_change_events(DONT_CARE_SERVICE, SOME_WINDOW),
                 id="change-events"),
    pytest.param(lambda read: read.get_what_a_deployment_changed(DONT_CARE_SERVICE,
                                                                 SOME_REVISION),
                 id="what-a-deployment-changed"),
    pytest.param(lambda read: read.get_rollout_state(DONT_CARE_SERVICE),
                 id="rollout-state"),
    pytest.param(lambda read: read.get_rollout_progress(DONT_CARE_SERVICE),
                 id="rollout-progress"),
    pytest.param(lambda read: read.get_service_scaling(DONT_CARE_SERVICE),
                 id="service-scaling"),
    pytest.param(lambda read: read.get_placements(DONT_CARE_SERVICE),
                 id="placements"),
    pytest.param(lambda read: read.get_service_dependencies(DONT_CARE_SERVICE),
                 id="service-dependencies"),
    *EVERY_READ_OF_A_REPOSITORY
]

# Every read over a window of time, asked for the same one.
EVERY_READ_OVER_A_WINDOW = [
    pytest.param(lambda read: read.get_log_lines(service=SOME_SERVICE, window=SOME_WINDOW),
                 id="log-lines"),
    pytest.param(lambda read: read.get_metrics_summary(service=SOME_SERVICE, window=SOME_WINDOW),
                 id="metrics-summary"),
    pytest.param(lambda read: read.get_change_events(SOME_SERVICE, SOME_WINDOW),
                 id="change-events")
]


@pytest.mark.unit
def test_a_read_client_waits_for_an_answer_as_long_as_its_endpoint_says() -> None:
    # Above the slowest tool this tier serves, a read of a whole repository's
    # archive: waited for less, that read is asked again and lost again. The
    # figure is the endpoint's, which the settings give it, and not one the
    # client keeps.
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: read_mcp(AN_ENDPOINT_WAITING_SOME_BOUND, receipts=_dont_care_receipts(),
                             builds_client=builds)
        ) \
        .then(
            _it_was_built_waiting(builds, SOME_ANSWER_BOUND)
        )


@pytest.mark.unit
def test_a_read_client_is_given_no_session_by_a_tier_of_another_contract() -> None:
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: read_mcp(AN_ENDPOINT_WAITING_SOME_BOUND, receipts=_dont_care_receipts(),
                             builds_client=builds)
        ) \
        .then(
            _it_was_built_speaking(builds, READ_TIER_CONTRACT)
        )


@pytest.mark.unit
def test_a_read_client_makes_its_calls_for_no_run() -> None:
    # A read changes nothing, so which claim of a run it is made for is nothing
    # this tier asks - and it is said to the client, not left for it to assume.
    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: read_mcp(AN_ENDPOINT_WAITING_SOME_BOUND, receipts=_dont_care_receipts(),
                             builds_client=builds)
        ) \
        .then(
            _it_was_built_holding_nothing(builds)
        )


@pytest.mark.unit
def test_a_read_client_hands_its_answered_calls_to_the_receipts_its_process_keeps() -> None:
    # The very ones the process built over the run it holds: a client filing
    # anywhere else leaves the reads in no log, and nothing says so.
    the_process_s_receipts = _dont_care_receipts()

    Scenario() \
        .given(
            builds := create_autospec(McpClient)
        ) \
        .when(
            lambda: read_mcp(AN_ENDPOINT_WAITING_SOME_BOUND,
                             receipts=the_process_s_receipts, builds_client=builds)
        ) \
        .then(
            _it_was_built_filing_with(builds, the_process_s_receipts)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_READ)
def test_every_read_is_asked_as_a_read(asking: Callable[[ReadTier], object]) -> None:
    # A read changes nothing, so one whose answer was lost is asked again and
    # fails as that asking failed - never as a change nobody can account for.
    # Said outright on every call, rather than left to whatever the transport
    # assumes.
    Scenario() \
        .given(
            client := create_autospec(McpClient, instance=True)
        ) \
        .when(
            attempting(lambda: asking(ReadTier(client)))
        ) \
        .then(
            _it_was_asked_as_a_read(client)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", [*EVERY_READ_OF_A_REPOSITORY,
                                    *EVERY_READ_OF_WHAT_A_SERVICE_DID])
def test_a_read_about_one_service_says_which(
        asking: Callable[[ReadTier], object]) -> None:
    Scenario() \
        .given(
            client := create_autospec(McpClient, instance=True)
        ) \
        .when(
            attempting(lambda: asking(ReadTier(client)))
        ) \
        .then(
            _it_was_asked_about(client, SOME_SERVICE)
        )


@pytest.mark.unit
@pytest.mark.parametrize("asking", EVERY_READ_OVER_A_WINDOW)
def test_a_window_goes_out_as_the_two_texts_the_tier_takes_it_by(
        asking: Callable[[ReadTier], object]) -> None:
    # A read tier of another release is asked the same way: under another name it would
    # serve a window of its own choosing, and nothing would say so.
    Scenario() \
        .given(
            client := create_autospec(McpClient, instance=True)
        ) \
        .when(
            attempting(lambda: asking(ReadTier(client)))
        ) \
        .then(
            _it_was_asked_with(client, window_start=to_iso(SOME_WINDOW.start),
                               window_end=to_iso(SOME_WINDOW.end))
        )


@pytest.mark.unit
def test_an_alert_s_moment_goes_out_as_text_and_no_window_with_it() -> None:
    # The window is then the tier's to derive, and it derives one only where it is
    # named no end of any.
    Scenario() \
        .given(
            client := create_autospec(McpClient, instance=True)
        ) \
        .when(
            attempting(lambda: ReadTier(client).get_metrics_summary(service=SOME_SERVICE,
                                                                    alert_time=SOME_MOMENT))
        ) \
        .then(
            _it_was_asked_with(client, alert_time=to_iso(SOME_MOMENT), window_start=None,
                               window_end=None)
        )


@pytest.mark.unit
def test_the_tier_offers_what_its_own_session_lists() -> None:
    # The offer is read off the tier the agent will ask, never a listing kept
    # anywhere else: that would be a second definition of every tool.
    some_tool = "get_rollout_state"

    Scenario() \
        .given(
            session := _a_session_listing(some_tool)
        ) \
        .when(
            lambda: ReadTier(session).offered({some_tool: frozenset()})
        ) \
        .then(
            the_tools_offered_are([some_tool])
        )


@pytest.mark.unit
def test_leaving_the_tier_closes_its_session() -> None:
    # A process holds the tier for its life and leaves it on the way out; a
    # session left open is a thread and a socket nobody owns.
    Scenario() \
        .given(
            session := create_autospec(McpClient, instance=True)
        ) \
        .when(
            lambda: _held_and_left(ReadTier(session))
        ) \
        .then(
            _the_session_was_closed(session)
        )


def _a_session_listing(*names: str) -> Any:
    """A session to a read tier listing these tools, each taking nothing."""
    session = create_autospec(McpClient, instance=True)
    session.list_tools.return_value = [
        Tool(name=name, description="dont care what it does",
             input_schema={"type": "object", "properties": {}, "required": []})
        for name in names
    ]

    return session


def _held_and_left(tier: ReadTier) -> None:
    with tier:
        pass


def _the_session_was_closed(session: Any) -> Assertion[None]:
    def assertion(dont_care_left: None) -> bool:
        if session.close.call_count != 1:
            raise AssertionError(
                f"Expected leaving the tier to close its session once, and it was closed "
                f"{session.close.call_count} time(s)."
            )

        return True

    return assertion


def _it_was_asked_as_a_read(client: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if not client.call.called:
            raise AssertionError("Expected one call asked as a read, and none was made.")

        said = client.call.call_args.kwargs.get("asking", "nothing")

        if said is not Asking.READ:
            raise AssertionError(
                f"Expected [{client.call.call_args.args[0]}] asked as [{Asking.READ}], and it "
                f"was asked as [{said}]."
            )

        return True

    return assertion


def _it_was_asked_about(client: Any, service: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        asked = [made.kwargs.get("service") for made in client.call.call_args_list]

        if asked != [service]:
            raise AssertionError(
                f"Expected one call asked about the service [{service}], and those made "
                f"were about {asked}."
            )

        return True

    return assertion


def _it_was_asked_with(client: Any, **expected: object) -> Assertion[object]:
    """That the one call made carried each of `expected`, whatever else it carried."""
    def assertion(dont_care_result: object) -> bool:
        if client.call.call_count != 1:
            raise AssertionError(f"Expected one call made, and there were "
                                 f"{client.call.call_count}.")

        carried = {name: client.call.call_args.kwargs.get(name, "nothing") for name in expected}

        if carried != expected:
            raise AssertionError(f"Expected [{client.call.call_args.args[0]}] asked with "
                                 f"{expected}, and it was asked with {carried}.")

        return True

    return assertion


def _dont_care_receipts() -> Any:
    """What keeps the calls' receipts, asked nothing by the client a case builds."""
    return create_autospec(Receipts, instance=True)


def _it_was_built_filing_with(builds: Any, receipts: Any) -> Assertion[object]:
    """The one client built was handed `receipts`, and not ones like them."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError("Expected a client built filing with the process's receipts, "
                                 "and none was built.")

        files_with = builds.call_args.kwargs.get("receipts")

        if files_with is not receipts:
            raise AssertionError(f"Expected the client built filing with [{receipts!r}], and it "
                                 f"was built filing with [{files_with!r}].")

        return True

    return assertion


def _it_was_built_speaking(builds: Any, contract: int) -> Assertion[object]:
    """The one client built was told which contract its tier speaks."""
    def assertion(dont_care_client: object) -> bool:
        speaks = builds.call_args.kwargs.get("contract") if builds.call_args else None

        if speaks != contract:
            raise AssertionError(f"Expected a client built speaking contract [{contract}], "
                                 f"got [{speaks}].")

        return True

    return assertion


def _it_was_built_waiting(builds: Any, seconds: float) -> Assertion[object]:
    """The one client built was told to wait `seconds` for each answer."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError(
                f"Expected a client built waiting [{seconds}]s for an answer, and none was "
                f"built."
            )

        waits = builds.call_args.kwargs.get("answered_within")

        if waits != seconds:
            raise AssertionError(
                f"Expected the client built waiting [{seconds}]s for an answer, and it "
                f"was built waiting [{waits}]s."
            )

        return True

    return assertion


def _it_was_built_holding_nothing(builds: Any) -> Assertion[object]:
    """The one client built was told outright that its process holds no run."""
    def assertion(dont_care_client: object) -> bool:
        if builds.call_args is None:
            raise AssertionError("Expected a client built holding no run, and none was built.")

        built_with = builds.call_args.kwargs

        if "holding" not in built_with:
            raise AssertionError(
                f"Expected the client to be told it holds no run, and it was told nothing "
                f"of one: it was built with [{sorted(built_with)}]."
            )

        if built_with["holding"] is not None:
            raise AssertionError(
                f"Expected the client built holding no run, and it was built on "
                f"[{built_with['holding']!r}]."
            )

        return True

    return assertion
