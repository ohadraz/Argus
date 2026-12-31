"""What a held MCP session promises, and what it must not get wrong.

The transport stopped being a function that opens a connection and became an
object that keeps one, which buys a session per process instead of a session per
tool call and costs two properties a fresh connection had for nothing: that a
second call works at all, and that a connection lost between calls is somebody
else's problem. Both are asserted here, against a real MCP server this suite can
take away and put back.

And it is traced, both halves of it. A call is a span on the side that asked,
measured, and carrying its context to the far side in the request's `_meta`;
the server answers inside it. The client's half is watched through an SDK's
in-memory tracer and meter handed to it; the server's half is reported by the
double itself, which is the only party that knows which trace it answered in.

And every call that was answered is handed to what keeps its receipt, once, and
no other call is: this is the one line every tool call of either tier passes, so
it is held here and in no caller's suite.
"""

from __future__ import annotations

import asyncio
import gc
import logging
import queue
import threading
import time
import warnings
from collections.abc import Callable, Iterator
from contextlib import suppress
from queue import Empty
from typing import Any, NamedTuple
from unittest.mock import call, create_autospec

import httpx2
import pytest
from argus_testkit import a_clock_reading
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from argus_testkit.logs import one_record_was_logged
from argus_testkit.scenario import Scenario, attempting, calling
from core import Fence, Holding, RunLost
from core.replay import Receipts
from core.telemetry import (
    ERROR_TYPE,
    GEN_AI_TOOL_NAME,
    MCP_CLIENT_OPERATION_DURATION,
    MCP_METHOD_NAME,
    MCP_TOOLS_CALL_METHOD,
)
from mcp.shared.exceptions import MCPError
from mcp.types import REQUEST_TIMEOUT, Tool
from mcp_transport import (
    PING_SECONDS,
    Asking,
    AskingBound,
    LostAfterSending,
    McpClient,
    McpToolError,
    McpUnreachable,
    WhichAsking,
    an_http_client_waiting,
)
from mitigation_contract import (
    ChangeRefusal,
    ChangeRefusalKind,
    DeploymentRef,
    DeploymentRollbackUndo,
    UndoDescriptor,
)
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanKind, StatusCode
from pydantic import TypeAdapter, ValidationError

from mcp_transport_test.framework.observing import (
    Observed,
    attributes_of,
    observing,
    the_context_of,
)
from mcp_transport_test.framework.traced_caller import (
    AskedTraced,
    TracedSpan,
    asked_from_a_traced_process,
)
from mcp_transport_test.framework.transport_double import (
    AN_UNREADABLE_REFUSAL_SAYS,
    THE_DOUBLE_SPEAKS,
    THE_KEY_A_CRASH_MISSED,
    WHAT_THE_DOUBLE_WAS_TOLD,
    RunningDouble,
    a_running_double,
)

# Long enough that the call has certainly reached the server, which takes
# milliseconds - and short enough that the test does not sit here.
LONG_ENOUGH_TO_BE_IN_FLIGHT = 0.5


# What the dawdling call would have taken had closing not ended it, and how long
# this waits for it to come back one way or the other.
LONGER_THAN_THE_TEST_WILL_WAIT = 30.0
LONG_ENOUGH_TO_HAVE_COME_BACK = 15.0


# How long the asking, handshake, list or ping a case stalls on waits for its
# answer before the client gives it up - short, so the case does not sit here.
SOON_ENOUGH_TO_GIVE_UP = 0.5


# And every other tool's answer, in every case: longer than any tool here takes,
# the dawdle a closing client ends included, so nothing but what a case stalls
# on meets a bound - not a second asking made slow by a loaded machine.
PATIENT_PAST_ANY_CALL_HERE = 2 * LONGER_THAN_THE_TEST_WILL_WAIT


# Longer still, for the one case whose bound for everything that is not a call
# must be longer than its call bound.
MORE_PATIENT_THAN_ANY_CALL_HERE = 2 * PATIENT_PAST_ANY_CALL_HERE


# How long the double holds a ping in the one case about the ping's own bound:
# halfway between `SOON_ENOUGH_TO_GIVE_UP` and the bound a client given none
# waits (`PING_SECONDS`), so only a client keeping the bound it was given finds
# the session gone - wherever either of them moves.
LONGER_THAN_GIVING_UP_SHORTER_THAN_THE_DEFAULT_PING = (SOON_ENOUGH_TO_GIVE_UP + PING_SECONDS) / 2


# Which askings of a call to a tool a client gives up on soon.
ITS_FIRST_ASKING = frozenset({WhichAsking.FIRST})
ITS_SECOND_ASKING = frozenset({WhichAsking.SECOND})
BOTH_OF_ITS_ASKINGS = frozenset({WhichAsking.FIRST, WhichAsking.SECOND})


# MCP's own names for the requests a case has the double hold, as JSON-RPC
# methods: the handshake, a list of tools, a ping.
A_HANDSHAKE = "initialize"
A_LIST_OF_TOOLS = "tools/list"
A_PING = "ping"


# Sessions a client opened: the first, and the one it opened in place of it.
TWO_SESSIONS = 2


# What a server counts at its first asking, which is the only asking a server
# restarted beneath a client ever heard.
THE_FIRST_ASKING_A_SERVER_HEARD = 1


# A call asked once, and once more over a new session where the first got no
# answer.
BOTH_ASKINGS = 2

SOMETHING = TypeAdapter(list[str])
A_COUNT = TypeAdapter(int)
A_FENCE_HEARD = TypeAdapter(dict[str, object])
AN_ACTION_HEARD = TypeAdapter(dict[str, object])

NOTHING_IS_LISTENING_HERE = "http://0.0.0.0:8199/mcp"
DONT_CARE_TOOL = "say_something"
DONT_CARE_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"


# The double's tools a case names in what it asserts, as well as asks: one that
# counts every asking; one that stalls at every asking; four that stall at the
# first and, at every later one, refuse saying they left nothing, refuse as
# changed since, answer, or refuse as a lost run; one that ends its server's
# process on being asked; and the one that has the server forget a session
# after the next ping it answers.
COUNTING_TOOL = "count_an_asking"
STALLING_TOOL = "stall"
STALLING_THEN_LEAVING_NOTHING_TOOL = "stall_then_refuse_saying_it_left_nothing"
STALLING_THEN_CHANGED_SINCE_TOOL = "stall_then_refuse_as_changed_since"
STALLING_THEN_ANSWERING_TOOL = "stall_then_answer"
STALLING_THEN_LOST_RUN_TOOL = "stall_then_refuse_as_lost_run"
ENDING_THE_SERVER_TOOL = "end_the_server_on_being_asked"
FORGETTING_AFTER_A_PING_TOOL = "forget_a_session_after_the_next_ping"


# What `STALLING_THEN_ANSWERING_TOOL` answers its later askings with.
WHAT_THE_SECOND_ASKING_ANSWERED = ["something"]


# A tool of the double's asked with an argument, `seconds`, and what it answers
# once they have passed.
A_TOOL_ASKED_WITH_AN_ARGUMENT = "dawdle"
WHAT_THAT_TOOL_ANSWERS = ["eventually"]


# The platform the double's refusal names. A value the test owns rather than the
# production spelling imported, because what is asserted is that whatever the
# tier names travels intact - not that both sides agree with one constant.
PLATFORM = "some-deployment-platform"


# What the double leaves behind when it loses the platform mid-action, and the
# words it says about it. A real descriptor rather than an invented shape,
# because what is asserted is that this exact value survives the crossing - and a
# shape production never produces would prove nothing about the one it does.
WHAT_THE_TIER_SAID = "stopped answering after reconciliation was suspended"
WHAT_WAS_LEFT_BEHIND = DeploymentRollbackUndo(
    service="some-application",
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True
)


@pytest.fixture(scope="module")
def a_double_for_every_test() -> Iterator[RunningDouble]:
    """One real MCP server for every test that only asks it something: a
    process started once rather than once a test."""
    with a_running_double() as double:
        yield double


@pytest.fixture
def running_double(a_double_for_every_test: RunningDouble) -> Iterator[RunningDouble]:
    """The shared server, put back as it started after the test - after rather
    than before, so what a failed test left is still there while it is read.
    Never restarted, stopped or ended by a test: one that takes its server away
    has `a_double_of_its_own`."""
    yield a_double_for_every_test

    a_double_for_every_test.reset()


@pytest.fixture
def a_double_of_its_own() -> Iterator[RunningDouble]:
    """A real MCP server for one test alone, which it may restart, stop or end."""
    with a_running_double() as double:
        yield double


@pytest.mark.component
def test_one_session_answers_every_call_made_over_it(
    running_double: RunningDouble
) -> None:
    """Three calls, one client, and no connection opened between them.

    The whole reason the transport holds a session: an investigation makes up to
    a dozen tool calls, and each one used to pay an HTTP setup and an MCP
    handshake to ask a question that takes milliseconds to answer.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, lambda client: [
                client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
                for _ in range(3)
            ])
        ) \
        .then(
            _every_call_answered(["something"], times=3)
        )


@pytest.mark.component
def test_what_a_server_was_told_comes_back_as_it_was_told(running_double: RunningDouble) -> None:
    # Asked by a process as it starts, which compares it with what it was told itself.
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, lambda client: client.what_it_was_told())
        ) \
        .then(
            the_answer_was(WHAT_THE_DOUBLE_WAS_TOLD)
        )


@pytest.mark.component
def test_what_a_server_was_told_is_asked_again_over_a_new_session(
    a_double_of_its_own: RunningDouble
) -> None:
    # A server restarted under a held session answers the next question over no session
    # it knows, and is up all the same.
    def asking_either_side_of_a_restart(client: McpClient) -> dict[str, str]:
        client.what_it_was_told()
        a_double_of_its_own.restart()

        return client.what_it_was_told()

    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking(a_double_of_its_own, asking_either_side_of_a_restart)
        ) \
        .then(
            the_answer_was(WHAT_THE_DOUBLE_WAS_TOLD)
        )


@pytest.mark.component
def test_the_tools_a_server_lists_come_back_in_its_order_as_it_declares_them(
    running_double: RunningDouble
) -> None:
    # The server owns its tools' definitions, and a client reads them rather
    # than keeping copies - every one, as declared: which of them anybody offers
    # a model, and whether it can be, is the offer's to decide.
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, lambda client: client.list_tools())
        ) \
        .then(
            all_of(
                _the_tools_listed_are([
                    "say_something", "refuse", "refuse_without_a_word", "crash",
                    "crash_without_a_word", "times_refused",
                    "refuse_as_exhausted",
                    "refuse_as_unreachable_platform",
                    "refuse_as_unreachable_platform_mid_action",
                    "refuse_saying_it_left_nothing", "refuse_saying_what_it_left",
                    "refuse_with_what_it_left", "refuse_as_lost_run",
                    "refuse_as_changed_since", "refuse_as_changed_since_after_the_change",
                    "the_fence_i_was_sent", "the_action_i_was_sent", "dawdle",
                    COUNTING_TOOL, STALLING_TOOL, "times_stalled",
                    STALLING_THEN_LEAVING_NOTHING_TOOL, STALLING_THEN_CHANGED_SINCE_TOOL,
                    STALLING_THEN_ANSWERING_TOOL, STALLING_THEN_LOST_RUN_TOOL,
                    "times_asked_stalling_first", ENDING_THE_SERVER_TOOL,
                    FORGETTING_AFTER_A_PING_TOOL, "the_trace_i_am_in", "refuse_unreadably"
                ]),
                _the_tool_listed_requires("dawdle", ["seconds"]),
                _the_tool_listed_is_described("refuse_as_exhausted",
                                              "Refuses the way a tier refuses")
            )
        )


@pytest.mark.component
def test_a_tool_that_refused_is_raised_rather_than_asked_again(
    running_double: RunningDouble
) -> None:
    """A refusal is an answer, and answers are not retried.

    The distinction the retry is built on. A tool that reported an error was
    reached, so a second session would carry the same refusal back - and for a
    write tool, asking twice is doing the thing twice. The count comes from the
    server's own process, which is the only place that can say how many times it
    was actually asked.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _refusing_once_and_counting)
        ) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _the_tool_was_asked(times=1)
        ))


@pytest.mark.component
def test_a_refusal_is_said_in_the_tools_own_words(running_double: RunningDouble) -> None:
    """What a tool said when it refused, and nothing the transport wrapped it in.

    The refusal is read by a person - in an escalation's reason, the timeline,
    the postmortem and a Slack line - and it used to arrive as the SDK's own
    "Error executing tool ..." inside the `repr` of a list of content blocks.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _refusing_once_and_counting)
        ) \
        .then(
            _what_was_raised_said("this tool always refuses")
        )


@pytest.mark.component
def test_a_refusal_without_a_word_still_says_whose_it_was(
    running_double: RunningDouble
) -> None:
    """A tool that refused in no words is named in their place.

    Stripping what the SDK put in front of a refusal leaves nothing where the
    tool said nothing, and an empty reason in an escalation tells a person
    neither what failed nor where to look.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _refusing_without_a_word)
        ) \
        .then(
            _what_was_raised_said("[refuse_without_a_word] failed and said nothing")
        )


@pytest.mark.component
def test_a_failure_nobody_foresaw_is_said_with_its_type(running_double: RunningDouble) -> None:
    """A tool that failed in a way its server did not declare foreseen is said
    by the failure's type and its words.

    A `KeyError` says only the key it missed, and `'createdAt'` alone in an
    escalation's reason tells a person neither that a key was missing nor
    where to look.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _failing_at("crash"))
        ) \
        .then(
            _what_was_raised_said(f"{KeyError.__name__}: {THE_KEY_A_CRASH_MISSED!r}")
        )


@pytest.mark.component
def test_a_failure_nobody_foresaw_that_said_nothing_is_said_by_its_type(
    running_double: RunningDouble
) -> None:
    """A failure nobody foresaw, with no words of its own, is named by its type:
    a bare `TimeoutError` says what happened, and "failed and said nothing"
    does not."""
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _failing_at("crash_without_a_word"))
        ) \
        .then(
            _what_was_raised_said(TimeoutError.__name__)
        )


@pytest.mark.component
def test_a_refusal_the_server_gave_as_exhausted_says_so_to_the_caller(
    running_double: RunningDouble
) -> None:
    """A tool refusing because there is nothing left to do is its own answer.

    The distinction a walk acts on. A tier that cannot make a deployment larger
    than it already is has not failed - it has answered - and a caller that read
    that as a failure would wake a human while the explanation that actually
    caused the incident sat untried further down the list. So the refusal's kind
    crosses the wire and arrives as itself, because the alternative is matching
    on the words of a sentence somebody will rewrite.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_as_exhausted)) \
        .then(_refused_as(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.component
def test_an_ordinary_refusal_is_not_read_as_an_exhausted_action(
    running_double: RunningDouble
) -> None:
    """A broken tool is still a broken tool.

    The other half, and the one that decides whether the first is worth having: a
    transport that read every refusal as exhausted would satisfy the test above
    and quietly turn every platform outage into a candidate being skipped.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_once_and_counting)) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.EXHAUSTED)
        ))


@pytest.mark.component
def test_a_call_made_while_a_run_is_held_says_which_claim_it_is_made_for(
    running_double: RunningDouble
) -> None:
    # What the write tier decides a change by: a change made for a claim the run
    # has moved past is a second walk acting on somebody else's incident. In
    # each call's `_meta` rather than in a header, because the session is held
    # and its headers were fixed before any run was claimed.
    some_fence = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
    holding = Holding()

    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking_while_holding(running_double, holding, some_fence, _the_fence_sent)
        ) \
        .then(
            the_answer_was({"run_id": some_fence.run_id, "epoch": some_fence.epoch})
        )


@pytest.mark.component
def test_each_call_says_the_claim_held_as_it_is_made(running_double: RunningDouble) -> None:
    # A worker's write client is one session for the life of the process, and
    # the process walks one run after another over it. A claim read once, when
    # the session opened, would be the first run's claim said for every run
    # after it.
    some_first_run = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
    some_next_run = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000002", epoch=1)
    holding = Holding()

    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking_holding(running_double, holding, lambda client: [
                _the_fence_sent_while_holding(holding, some_first_run, client),
                _the_fence_sent_while_holding(holding, some_next_run, client)
            ])
        ) \
        .then(
            the_answer_was([
                {"run_id": some_first_run.run_id, "epoch": some_first_run.epoch},
                {"run_id": some_next_run.run_id, "epoch": some_next_run.epoch}
            ])
        )


@pytest.mark.component
@pytest.mark.parametrize("holding", [None, Holding()], ids=["no-holding", "nothing-held"])
def test_a_call_made_while_no_run_is_held_names_none(
    holding: Holding | None, running_double: RunningDouble
) -> None:
    # A web route's read, or a worker between runs. The tier answers a change
    # that names no run as an ordinary refusal, so naming none here must not
    # be naming some other run.
    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking_holding(running_double, holding, _the_fence_sent)
        ) \
        .then(
            the_answer_was({})
        )


@pytest.mark.component
def test_a_call_made_while_an_action_is_taken_says_which_action_it_is_made_for(
    running_double: RunningDouble
) -> None:
    # What the write tier marks a platform write with: the action row the write
    # is made for, beside the claim it is made under. Read as the call is made,
    # as the claim is, because one client serves every action a walk takes.
    some_fence = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
    some_action_id = "6f1c1d2e-0000-4000-8000-0000000000a1"
    holding = Holding()

    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking_while_holding(running_double, holding, some_fence,
                                  lambda client: _the_action_sent_while_acting_for(
                                      holding, some_action_id, client
                                  ))
        ) \
        .then(
            the_answer_was({"action_id": some_action_id})
        )


@pytest.mark.component
def test_a_call_made_while_no_action_is_taken_names_none(running_double: RunningDouble) -> None:
    # A read the walk makes while it holds the run, or a change it makes that is
    # no platform write: naming an action there would put some other action's
    # id on whatever it changes.
    some_fence = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
    holding = Holding()

    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking_while_holding(running_double, holding, some_fence, _the_action_sent)
        ) \
        .then(
            the_answer_was({})
        )


@pytest.mark.component
def test_a_refusal_the_server_gave_as_a_lost_run_says_so_and_is_not_asked_again(
    running_double: RunningDouble
) -> None:
    # The walk stops on it, writing nothing more - so it arrives as the walk's
    # own `RunLost` rather than as a tool that broke. And it is not asked again
    # over a new session: the run is lost over every session there is.
    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking(running_double, _refusing_as_a_lost_run_and_counting)
        ) \
        .then(all_of(
            _what_was_raised_was(RunLost),
            _the_tool_was_asked(times=1)
        ))


@pytest.mark.component
def test_an_ordinary_refusal_is_not_read_as_a_lost_run(
    running_double: RunningDouble
) -> None:
    # A walk told its run was lost writes nothing more, so a broken tool read as
    # one would end an incident in silence rather than at a human.
    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _asking(running_double, _refusing_once_and_counting)
        ) \
        .then(
            _what_was_raised_was_not(RunLost)
        )


@pytest.mark.component
@pytest.mark.parametrize(
    ("tool", "performed"),
    [("refuse_as_changed_since", False), ("refuse_as_changed_since_after_the_change", True)],
    ids=["suspension-alone", "change-landed"]
)
def test_a_refusal_the_server_gave_as_changed_since_says_so_with_what_it_left(
    tool: str, *, performed: bool, running_double: RunningDouble
) -> None:
    """A tool refusing because somebody else changed the estate since the plan.

    The distinction the walk hands an incident to a person on: somebody is
    acting on the service now, and Argus does not act beside them. The kind
    crosses the wire and arrives as itself, for the reason an exhausted action's
    does. What an earlier asking of the action left travels with it, because it
    is recorded nowhere else - and whether that included the change itself, since
    the walk records an action whose change landed and was overtaken as
    performed, and one that landed only a suspension as not.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with(tool))) \
        .then(all_of(
            _refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _what_it_left_behind_is_known(expected=True),
            _what_it_left_behind_is(WHAT_WAS_LEFT_BEHIND),
            _its_change_is_said_performed(expected=performed)
        ))


@pytest.mark.component
def test_an_ordinary_refusal_is_not_read_as_changed_since(
    running_double: RunningDouble
) -> None:
    # A walk told somebody else changed the estate hands the incident to a
    # person, so a broken tool read as one would escalate while candidates sat
    # untried.
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_once_and_counting)) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.CHANGED_SINCE)
        ))


@pytest.mark.component
def test_the_session_still_serves_calls_after_a_tool_refused(
    running_double: RunningDouble
) -> None:
    """A refusal leaves the connection where it was.

    The other half of the rule above: a tool error must not be read as the
    session having failed, or every refused write would throw away a connection
    that was working perfectly.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _refusing_then_asking_something_else)
        ) \
        .then(
            _the_answer_is(["something"])
        )


@pytest.mark.component
def test_a_call_is_answered_after_the_server_it_was_held_to_restarted(
    a_double_of_its_own: RunningDouble
) -> None:
    """The failure a per-call connection could not have.

    A worker holds its sessions for as long as it lives, so a server restarted
    beneath it - a deploy, an idle timeout, a crash - would otherwise poison
    every tool call that worker makes for the rest of its life. One rebuild, and
    the incident being walked never learns anything happened.
    """
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking(a_double_of_its_own, _asking_either_side_of_a_restart(a_double_of_its_own))
        ) \
        .then(
            _the_answer_is(["something"])
        )


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_finds_by_its_ping_that_the_server_restarted_and_runs_once(
    a_double_of_its_own: RunningDouble
) -> None:
    """A server restarted beneath a held session is found restarted by the ping
    sent before a call that must not run twice, and the call is sent once, over
    a new session.

    The new server answers the ping over a session it never opened with a 404,
    so the held session is replaced before the call leaves this process. Read
    any other way, a write server's routine restart would end the next restart
    Argus asked for at a human. The count is the new server's own, which heard
    the asking once.
    """
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking(a_double_of_its_own,
                    _counting_once_only_either_side_of_a_restart(a_double_of_its_own))
        ) \
        .then(
            _the_count_is(THE_FIRST_ASKING_A_SERVER_HEARD)
        )


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_turned_away_as_over_a_session_not_held_runs_once(
    running_double: RunningDouble,
    caplog: pytest.LogCaptureFixture
) -> None:
    """A call that must not run twice, turned away over a session the server
    forgot after answering its ping, is asked again over a new session - and
    runs once.

    The one failure after sending that proves the tool never ran: a server
    answers a request over a session it does not hold with a 404, before any
    tool is asked anything, and the SDK says so as "Session terminated". The
    ping went through, so it is the call itself that meets it - which is what a
    server restarted between the ping and the call does.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking(running_double, _counting_once_only_over_a_session_forgotten_after_its_ping)
        ) \
        .then(all_of(
            _the_count_is(THE_FIRST_ASKING_A_SERVER_HEARD),
            one_record_was_logged(caplog, "mcp_transport.client", logging.WARNING,
                                  "asking for a tool call again over a new session",
                                  values={"tool": COUNTING_TOOL})
        ))


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_is_asked_again_where_no_session_could_be_had(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing was sent: there was no session to send it over. So the call is
    # asked again over a new one exactly as any call is, and fails as a server
    # that could not be reached - which says nothing was done - rather than as a
    # call lost after it was sent, which says nobody can tell.
    Scenario() \
        .when(
            attempting(_asking_once_only_a_client_at(NOTHING_IS_LISTENING_HERE))
        ) \
        .then(all_of(
            an_error_was_raised(McpUnreachable),
            one_record_was_logged(caplog, "mcp_transport.client", logging.WARNING,
                                  "asking for a tool call again over a new session",
                                  values={"tool": DONT_CARE_TOOL},
                                  failure=McpUnreachable)
        ))


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_that_got_no_answer_is_lost_after_sending(
    running_double: RunningDouble
) -> None:
    """A call the server received and never answered is not asked again when
    asking again could do the thing twice.

    A restart and a discard carry no mark a second asking could find, so a
    second asking is a second restart. What the walk is told instead is that
    the call was sent and nothing can say whether it was carried out - a type of
    its own, because it is neither a tool's refusal (nothing answered) nor an
    unreachable server (something was reached). The tool is named in it, for
    whoever reads why the incident was handed over.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_TOOL, ITS_FIRST_ASKING,
                                     _stalling_once_only_and_counting(running_double))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _what_was_said_names(STALLING_TOOL),
            _the_tool_was_asked(times=1)
        ))


@pytest.mark.component
def test_a_call_that_got_no_answer_ends_at_the_bound_its_client_was_given(
    running_double: RunningDouble
) -> None:
    """A client given nothing but its own bound gives a call that got no answer
    up once it has waited that long - not later, and not never.

    The point of the bound. A tool answers nothing on its stream until it
    returns, and the SDK swallows a stream that ends, so a call nothing bounds
    waits for an answer for ever. Every tier's client is built this way, with
    one bound for every asking.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_bounded_only_by(running_double, SOON_ENOUGH_TO_GIVE_UP,
                                    _stalling_once_only_and_counting(running_double))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_tool_was_asked(times=1)
        ))


@pytest.mark.component
def test_a_server_that_never_answers_the_handshake_is_unreachable_at_the_handshake_s_bound(
    running_double: RunningDouble
) -> None:
    """A server that took the connection and never answered the handshake is
    found unreachable once the handshake has waited its own bound - not the
    bound a tool's answer waits, and not never.

    A tool's bound is as long as the tier's slowest tool may take - the write
    tier's is twelve minutes - and a handshake is no tool's work. A read is
    asked again over a new session, whose handshake waits its own bound too:
    both are held here, and nothing was sent.
    """
    Scenario() \
        .given(
            running_double,
            calling(lambda: running_double.hold_the_next(
                A_HANDSHAKE, times=TWO_SESSIONS, seconds=LONGER_THAN_THE_TEST_WILL_WAIT
            ))
        ) \
        .when(
            _asking_with_no_patience_for_what_is_not_a_call(running_double, _asking_once)
        ) \
        .then(all_of(
            _what_was_raised_was(McpUnreachable),
            _the_double_held(running_double, A_HANDSHAKE, times=TWO_SESSIONS)
        ))


@pytest.mark.component
def test_a_server_that_speaks_another_contract_is_one_no_session_can_be_had_to(
    running_double: RunningDouble
) -> None:
    # While a release goes out the two are of two releases, and what one says the
    # other reads into shapes of its own. So nothing is asked of it, and whoever
    # reads why is told which of the two is behind.
    some_later_contract = THE_DOUBLE_SPEAKS + 1

    Scenario() \
        .given(
            running_double
        ) \
        .when(
            _the_failure_of_a_client_speaking(some_later_contract, running_double)
        ) \
        .then(
            _it_says_both_contracts(THE_DOUBLE_SPEAKS, some_later_contract)
        )


@pytest.mark.component
def test_a_list_of_tools_that_got_no_answer_ends_at_the_bound_for_what_is_not_a_call(
    running_double: RunningDouble
) -> None:
    """A list of a server's tools that got no answer ends once it has waited
    the bound for everything that is not a tool call - as the handshake does,
    and not at the bound a tool's answer waits.

    A list is no tool's work either, the SDK's own after a session's first call
    to a tool included. The list is asked again over a new session, whose list
    is held too; that session's handshake waits the same short bound, so on a
    loaded machine the second asking may end at the handshake instead - either
    way it ends, and it is the list that was held.
    """
    Scenario() \
        .given(
            running_double,
            calling(lambda: running_double.hold_the_next(
                A_LIST_OF_TOOLS, times=TWO_SESSIONS, seconds=LONGER_THAN_THE_TEST_WILL_WAIT
            ))
        ) \
        .when(
            _asking_with_no_patience_for_what_is_not_a_call(running_double, _listing)
        ) \
        .then(all_of(
            _a_failure_came_back(),
            _the_double_held_some(running_double, A_LIST_OF_TOOLS)
        ))


@pytest.mark.component
def test_a_bound_for_one_asking_never_waits_past_the_client_s_own(
    running_double: RunningDouble
) -> None:
    """A bound given for one asking can shorten its wait and never lengthen it:
    the bound a client was built with is the longest any asking waits.

    The tier sets that bound as the longest its slowest tool may take, and an
    asking let past it would wait on an answer the tier has given up on.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_bounded_by_and_told_to_wait_longer(
                running_double, _stalling_once_only_and_counting(running_double)
            )
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_tool_was_asked(times=1)
        ))


@pytest.mark.component
def test_a_change_asked_once_whose_ping_waited_out_its_bound_is_sent_over_a_new_session(
    running_double: RunningDouble
) -> None:
    """The ping before a change asked once waits the bound its client was
    given, and a session whose ping waited it out is replaced before the change
    is sent - which is then sent once, and answered.

    The ping is held here longer than that bound and shorter than the bound a
    client given none waits, so a client keeping only the default would find
    the same session answering and send the change over it.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience_for_a_ping(
                running_double, _counting_once_only_after_a_ping_held(running_double)
            )
        ) \
        .then(all_of(
            _the_count_is(THE_FIRST_ASKING_A_SERVER_HEARD),
            _the_double_saw(running_double, A_HANDSHAKE, times=TWO_SESSIONS)
        ))


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_over_a_session_whose_server_stopped_is_unreachable(
    a_double_of_its_own: RunningDouble
) -> None:
    """A held session whose server has gone is found gone before the call is
    sent, and the call fails as a server that could not be reached.

    Sent, its POST is refused at the connection, which takes the transport down
    and leaves the call to end as a call lost after it was sent - so a write
    server stopped for a moment would hand the next restart Argus asked for to
    a person, over a restart that never left this process. Nothing was sent,
    and an unreachable server says exactly that.
    """
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking_with_no_patience_for_a_ping(
                a_double_of_its_own, _asking_once_only_after_the_server_stopped(a_double_of_its_own)
            )
        ) \
        .then(all_of(
            _what_was_raised_was(McpUnreachable),
            _what_was_raised_was_not(LostAfterSending)
        ))


@pytest.mark.component
def test_a_held_session_is_opened_over_an_http_client_waiting_its_bound_and_closed_with_it(
    running_double: RunningDouble
) -> None:
    # Built and then handed to the SDK, or the SDK builds one of its own that
    # waits five minutes to read: an answer slower than that is dropped, and
    # the call is left waiting for it for ever. So the session's requests travel
    # over the client this built for the bound, and closing puts it down.
    Scenario() \
        .given(
            running_double,
            opened := _HttpClientsOpened()
        ) \
        .when(
            _asking_over(running_double, opened, DONT_CARE_TOOL)
        ) \
        .then(all_of(
            _one_was_opened_waiting(opened, PATIENT_PAST_ANY_CALL_HERE),
            _the_session_travelled_over_it(opened, running_double.url),
            _it_was_closed_with_the_client(opened)
        ))


@pytest.mark.component
@pytest.mark.parametrize("asked", [
    lambda client: client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ),
    lambda client: client.list_tools(),
    lambda client: client.what_it_was_told()
], ids=["a call", "a listing", "what it was told"])
def test_what_is_asked_of_a_closed_client_is_refused_and_leaves_nothing_unawaited(
    asked: Callable[[McpClient], object], running_double: RunningDouble
) -> None:
    # Refused before there is a coroutine: one built first is never awaited, and
    # Python says so at shutdown, just when somebody is reading the output.
    Scenario() \
        .given(running_double) \
        .when(
            _asking_a_closed_client(running_double, asked)
        ) \
        .then(all_of(
            _the_refusal_was(McpUnreachable),
            _no_coroutine_was_left_unawaited()
        ))


@pytest.mark.component
def test_a_held_session_s_http_client_waits_as_long_as_what_is_not_a_call_where_that_is_longer(
    running_double: RunningDouble
) -> None:
    # A tier may set its call bound under the bound for everything that is not
    # a call. An HTTP client reading only for the call bound would then drop a
    # handshake's answer the session is still waiting for - and the SDK, which
    # swallows a read that timed out, would leave the handshake waiting out its
    # whole bound for an answer already gone.
    Scenario() \
        .given(
            running_double,
            opened := _HttpClientsOpened()
        ) \
        .when(
            _asking_over_with_more_patience_for_what_is_not_a_call(
                running_double, opened, DONT_CARE_TOOL
            )
        ) \
        .then(
            _one_was_opened_waiting(opened, MORE_PATIENT_THAN_ANY_CALL_HERE)
        )


@pytest.mark.component
def test_a_change_that_may_be_asked_again_and_got_no_answer_either_time_is_lost_after_sending(
    running_double: RunningDouble
) -> None:
    """A change that may be asked again is asked once more where it got no
    answer - and where that asking got none either, it is lost after sending.

    A write whose second asking finds its own mark is answered as made, so
    asking again is how a lost answer is recovered. But the first asking was
    sent, and may be carrying the change out still; a change no asking answered
    says nothing can say whether it was carried out, as a change asked once
    does, rather than raising the second asking's own failure.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_TOOL, BOTH_OF_ITS_ASKINGS,
                                     _stalling_and_counting(running_double))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_tool_was_asked(times=BOTH_ASKINGS)
        ))


@pytest.mark.component
def test_a_read_that_got_no_answer_either_time_raises_the_second_asking_s_failure(
    running_double: RunningDouble
) -> None:
    """A read is asked once more where it got no answer, as a change that may be
    asked again is - and where that asking got none either, it fails as the
    second asking failed, not as lost after sending.

    A read changes nothing: there is nothing out there that nobody can account
    for, so nothing for "nothing can say whether it was carried out" to say.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_TOOL, BOTH_OF_ITS_ASKINGS,
                                     _stalling_and_counting(running_double, kind=Asking.READ))
        ) \
        .then(all_of(
            _what_was_raised_was_the_sdk_s_timeout(),
            _what_was_raised_was_not(LostAfterSending),
            _the_tool_was_asked(times=BOTH_ASKINGS)
        ))


@pytest.mark.component
def test_a_change_that_may_be_asked_again_sent_and_unanswered_whose_server_then_went_is_lost(
    a_double_of_its_own: RunningDouble
) -> None:
    """A change sent and left unanswered, whose server is gone by its second
    asking, is lost after sending - not a server that could not be reached.

    The second asking proves nothing was sent that time; the first was sent,
    and the server may have carried it out before it went. An unreachable
    server says nothing was done, which nobody here knows.
    """
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking_with_no_patience(a_double_of_its_own, ENDING_THE_SERVER_TOOL, ITS_FIRST_ASKING,
                                     _asking_a_server_that_ends_on_being_asked)
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _what_was_raised_was_not(McpUnreachable)
        ))


@pytest.mark.component
def test_a_call_unanswered_and_then_refused_saying_it_left_nothing_is_lost_after_sending(
    running_double: RunningDouble
) -> None:
    """A call whose first asking got no answer, and whose second the tier
    refused before changing anything, is lost after sending.

    The refusal speaks for the second asking alone: the first was sent, and may
    be carrying the change out still. Raised as it came, it would tell the walk
    nothing was left behind by a call that may have left a change.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_THEN_LEAVING_NOTHING_TOOL,
                                     ITS_FIRST_ASKING,
                                     _refused_after_a_stall(STALLING_THEN_LEAVING_NOTHING_TOOL))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _what_was_raised_was_not(McpToolError)
        ))


@pytest.mark.component
def test_a_call_unanswered_and_then_refused_as_changed_since_is_raised_as_it_came(
    running_double: RunningDouble
) -> None:
    """A call whose first asking got no answer, and whose second found
    somebody else acting on the service, is the refusal the second asking got,
    carrying what it left.

    Changed since is an answer about the world, whichever asking it came to:
    the tier read the estate after whatever the first asking did, and says what
    of this claim's it found landed. The walk escalates on it, as it does on
    the first asking's.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_THEN_CHANGED_SINCE_TOOL,
                                     ITS_FIRST_ASKING,
                                     _refused_after_a_stall(STALLING_THEN_CHANGED_SINCE_TOOL))
        ) \
        .then(all_of(
            _refused_as(ChangeRefusalKind.CHANGED_SINCE),
            _what_it_left_behind_is(WHAT_WAS_LEFT_BEHIND),
            _what_was_raised_was_not(LostAfterSending)
        ))


@pytest.mark.component
def test_a_call_unanswered_and_then_answered_comes_back_with_the_second_asking_s_answer(
    running_double: RunningDouble
) -> None:
    """A call whose first asking got no answer, and whose second was answered,
    is that answer - asked twice, and lost neither time.

    The second asking is how a lost answer is recovered: a write whose second
    asking finds its own change answers as made, and that answer is the call's.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_THEN_ANSWERING_TOOL,
                                     ITS_FIRST_ASKING,
                                     _asked_after_a_stall_and_counting(
                                         running_double, STALLING_THEN_ANSWERING_TOOL))
        ) \
        .then(all_of(
            _the_answer_is(WHAT_THE_SECOND_ASKING_ANSWERED),
            _the_tool_was_asked(times=BOTH_ASKINGS)
        ))


@pytest.mark.component
def test_a_call_unanswered_and_then_refused_as_a_lost_run_is_the_lost_run(
    running_double: RunningDouble
) -> None:
    """A call whose first asking got no answer, and whose second was refused
    because the run had moved on, is the walk's own `RunLost`.

    The run is lost whatever the first asking did, and the walk stops on it
    writing nothing more - as it does on a first asking refused so.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_THEN_LOST_RUN_TOOL,
                                     ITS_FIRST_ASKING,
                                     _asked_after_a_stall_and_counting(
                                         running_double, STALLING_THEN_LOST_RUN_TOOL))
        ) \
        .then(all_of(
            _what_was_raised_was(RunLost),
            _the_tool_was_asked(times=BOTH_ASKINGS)
        ))


@pytest.mark.component
def test_a_call_whose_first_asking_never_ran_and_whose_second_got_no_answer_is_lost(
    a_double_of_its_own: RunningDouble
) -> None:
    """A call that may be asked again, turned away over a session the restarted
    server never opened, and asked again over a new one that got no answer, is
    lost after sending - asked once.

    The first asking provably never ran: the server answered "Session
    terminated" before any tool was asked anything. The second was sent and may
    be running still, which is all a lost call ever says.
    """
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking_with_no_patience(a_double_of_its_own, STALLING_TOOL, ITS_SECOND_ASKING,
                                     _stalling_after_a_restart_and_counting(a_double_of_its_own))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_tool_was_asked(times=THE_FIRST_ASKING_A_SERVER_HEARD)
        ))


@pytest.mark.component
def test_a_call_not_to_be_asked_twice_turned_away_and_then_unanswered_is_lost_asked_once(
    running_double: RunningDouble
) -> None:
    """The same for a call that must not run twice: turned away over a session
    the server forgot after answering its ping, asked again over a new one, and
    left unanswered there - lost after sending, and asked once.

    Asking again was safe because the first asking never ran; the second was
    sent, so it is not asked a third time.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_TOOL, ITS_SECOND_ASKING,
                                     _stalling_once_only_over_a_session_forgotten(running_double))
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_tool_was_asked(times=THE_FIRST_ASKING_A_SERVER_HEARD)
        ))


@pytest.mark.component
def test_a_server_that_cannot_be_reached_is_reported_as_unreachable() -> None:
    """Nothing listening is `McpUnreachable`, not a hang and not a tool error.

    A caller acts on the difference: a tool that refused said something about
    the world, and a server that was never reached said nothing at all.
    """
    Scenario() \
        .given(NOTHING_IS_LISTENING_HERE) \
        .when(
            attempting(_asking_a_client_at(NOTHING_IS_LISTENING_HERE))
        ) \
        .then(
            an_error_was_raised(McpUnreachable)
        )


@pytest.mark.component
def test_a_refusal_the_server_gave_as_an_unreachable_platform_says_so(
    running_double: RunningDouble
) -> None:
    """A tool that could not reach the platform it acts through is its own answer.

    The distinction the walk narrows itself on. Five of the seven generic
    mitigations act through one deployment platform, so a platform that is not
    answering has taken five actions away at once - and a caller that read that
    as this one action failing would escalate while a flag it could revert in
    seconds sat untried. The kind crosses the wire and arrives as itself, for
    the reason an exhausted action's does: the alternative is matching on the words
    of a sentence somebody will rewrite.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_as_an_unreachable_platform)) \
        .then(all_of(
            _refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_was_said_names(PLATFORM)
        ))


@pytest.mark.component
def test_an_ordinary_refusal_is_not_read_as_an_unreachable_platform(
    running_double: RunningDouble
) -> None:
    """A broken tool is still a broken tool.

    The other half, and the one that decides whether the first is worth having: a
    transport that read every refusal as an unreachable platform would pass the
    test above and quietly have the walk write off four actions whenever one tool
    was merely broken.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_once_and_counting)) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE)
        ))


@pytest.mark.component
def test_an_unreachable_platform_is_not_reported_as_an_unreachable_server(
    running_double: RunningDouble
) -> None:
    """A reachable server whose platform is down is not a server that is gone.

    They look alike and mean opposite things. If the write server is gone, every
    action is unavailable whatever platform it acts through and there is nothing
    left to narrow to; if a platform is down, the actions on the other platform
    are still there to be tried. The types cannot collapse - one is an
    `McpToolError` and the other a `RuntimeError` - so what this holds is the
    reporting: the platform is named when it is the platform, and not named when
    the session itself could not be had.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_as_an_unreachable_platform)) \
        .then(all_of(
            _what_was_raised_was_not(McpUnreachable),
            _what_was_said_names(PLATFORM)
        ))


@pytest.mark.component
def test_a_server_that_could_not_be_reached_names_no_platform() -> None:
    """And the other direction: nothing was reached, so nothing is known.

    Separate from the test above it rather than folded in, because this one needs
    no server and that one needs a running double - and a single test that both
    starts a double and points at a dead port would be two arrangements holding
    one claim.
    """
    Scenario() \
        .given(NOTHING_IS_LISTENING_HERE) \
        .when(attempting(_asking_a_client_at(NOTHING_IS_LISTENING_HERE))) \
        .then(all_of(
            an_error_was_raised(McpUnreachable),
            _nothing_was_said_about_a_platform()
        ))


@pytest.mark.component
def test_a_platform_lost_after_something_landed_carries_what_it_left_behind(
    running_double: RunningDouble
) -> None:
    """The failure that is both: the platform is gone and the estate changed.

    Four of the five actions through this platform change something before the
    thing they were asked for - they suspend its reconciliation first, because it
    refuses otherwise. A platform that stops answering after that point has taken
    every action through it away *and* left an application un-reconciled, and a
    caller has to be told both: it narrows itself on the first, and something has
    to put back the second.

    Carried on the refusal, beside its words, as part of what the server
    answers the failed call with - and on the failure the caller raises, where
    the walk reads it.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(
            running_double, _refusing_as_an_unreachable_platform_that_changed_something
        )) \
        .then(all_of(
            _refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_it_left_behind_is(WHAT_WAS_LEFT_BEHIND),
            _what_was_said_names(PLATFORM)
        ))


@pytest.mark.component
def test_a_platform_lost_before_anything_landed_carries_nothing_to_put_back(
    running_double: RunningDouble
) -> None:
    """The ordinary case, and the one that says the field means something.

    Most of the time the platform is gone before the first write, so there is
    nothing to put back and the failure says so by carrying nothing. A transport
    that filled this in regardless would have every walk record a change nobody
    made.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_as_an_unreachable_platform)) \
        .then(all_of(
            _refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _it_left_nothing_behind()
        ))


@pytest.mark.component
def test_a_refusal_saying_it_left_nothing_is_known_to_have_changed_nothing(
    running_double: RunningDouble
) -> None:
    """A tier that refused before it asked for anything to change says so.

    The refusal is still an ordinary one - the platform answered and said no, so
    nothing is narrowed and nothing is spent - but a caller can now tell it from
    a failure nobody can account for, and say the estate is as it was.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with("refuse_saying_it_left_nothing"))) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.EXHAUSTED),
            _not_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_it_left_behind_is_known(expected=True),
            _it_left_nothing_behind()
        ))


@pytest.mark.component
def test_a_refusal_saying_what_it_left_carries_it_and_is_known(
    running_double: RunningDouble
) -> None:
    """A tier refused the action's own write after suspending reconciliation.

    The application is sitting un-reconciled, and the refusal is the only record
    of it - so it travels on the failure, and the failure says that is all.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with("refuse_saying_what_it_left"))) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_it_left_behind_is_known(expected=True),
            _what_it_left_behind_is(WHAT_WAS_LEFT_BEHIND)
        ))


@pytest.mark.component
def test_a_refusal_that_may_have_changed_more_still_carries_what_it_knows_it_left(
    running_double: RunningDouble
) -> None:
    """A tier whose change request may have landed, after one that surely did.

    Not known: the request whose answer was lost may be taking effect this
    second. What the earlier calls answered for is still carried, because the
    suspension they report is in place either way and something has to put it
    back.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with("refuse_with_what_it_left"))) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_it_left_behind_is_known(expected=False),
            _what_it_left_behind_is(WHAT_WAS_LEFT_BEHIND)
        ))


@pytest.mark.component
def test_an_ordinary_refusal_is_not_known_to_have_changed_nothing(
    running_double: RunningDouble
) -> None:
    """A tool that raised for a reason nobody foresaw has said nothing about the
    estate, and is not taken to have said it was untouched."""
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_once_and_counting)) \
        .then(all_of(
            _what_it_left_behind_is_known(expected=False),
            _it_left_nothing_behind()
        ))


@pytest.mark.component
@pytest.mark.parametrize(
    "tool", ["refuse_as_exhausted", "refuse_as_unreachable_platform"],
    ids=["exhausted", "unreachable platform"]
)
def test_a_refusal_of_its_own_kind_is_known_to_say_what_it_left(
    tool: str, running_double: RunningDouble
) -> None:
    """Both kinds already promise it: an exhausted action is spent before
    anything is touched, and a platform is only said to be unreachable where the
    tier can say what it left behind."""
    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with(tool))) \
        .then(_what_it_left_behind_is_known(expected=True))


@pytest.mark.component
def test_a_refusal_no_client_can_read_is_one_nobody_accounted_for(
    running_double: RunningDouble,
    caplog: pytest.LogCaptureFixture
) -> None:
    """A refusal whose kind the client does not know - a server of another
    version - is read as a failure that said nothing about the estate, not as
    one that left nothing; and said so in the log, since what was meant is lost.
    """
    caplog.set_level(logging.WARNING)

    Scenario() \
        .given(running_double) \
        .when(_asking(running_double, _refusing_with("refuse_unreadably"))) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _not_refused_as(ChangeRefusalKind.EXHAUSTED),
            _not_refused_as(ChangeRefusalKind.PLATFORM_UNREACHABLE),
            _what_it_left_behind_is_known(expected=False),
            _it_left_nothing_behind(),
            _what_was_said_names(AN_UNREADABLE_REFUSAL_SAYS),
            one_record_was_logged(caplog, "mcp_transport.client", logging.WARNING,
                                  "a refusal could not be read",
                                  values={"tool": "refuse_unreadably"})
        ))


@pytest.mark.component
def test_what_a_person_reads_is_not_the_payload(running_double: RunningDouble) -> None:
    """What the refusal left behind travels beside its words, never in them.

    The words are what a human is shown - the timeline, the postmortem, a Slack
    line - so the sentence has to arrive as the tier said it, the platform it
    could not reach named, and nothing encoded in it. Said exactly, because
    whatever its kind, the caller raises a refusal with its words and nothing
    else.
    """
    Scenario() \
        .given(running_double) \
        .when(_asking(
            running_double, _refusing_as_an_unreachable_platform_that_changed_something
        )) \
        .then(_what_was_raised_said(f"{PLATFORM} {WHAT_THE_TIER_SAID}"))


@pytest.mark.component
def test_a_caller_that_already_has_an_event_loop_is_answered_rather_than_crashed(
    running_double: RunningDouble
) -> None:
    """The hard failure the old transport was one async caller away from.

    Opening an event loop per call raises `RuntimeError` when the caller already
    has one. The session has a loop of its own, so the call is answered.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _asking_from_inside_a_loop(running_double, DONT_CARE_TOOL)
        ) \
        .then(
            _the_answer_is(["something"])
        )


@pytest.mark.component
def test_a_call_in_flight_when_the_client_closes_is_failed_rather_than_stranded(
    running_double: RunningDouble
) -> None:
    """Closing must not leave a caller on another thread waiting for ever.

    The client says it is safe to share, so a second thread may be inside a call
    when whoever owns the client closes it. The holder serving that call is gone
    by the time it looks again, and a tool call carries no deadline of its own -
    so a caller left waiting on a session that is never coming back waits for
    the life of the process.
    """
    Scenario() \
        .given(running_double) \
        .when(
            _closing_while_a_call_is_in_flight(running_double)
        ) \
        .then(
            _what_was_raised_was(McpUnreachable)
        )


@pytest.mark.component
def test_a_tool_call_is_a_client_span_named_for_the_tool(
    running_double: RunningDouble
) -> None:
    # The MCP conventions' name, `{method} {tool}`, and its kind: a call out of
    # this process to a server somewhere else.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _asking_while_observed(running_double, observed, DONT_CARE_TOOL)
        ) \
        .then(
            _the_tool_call_span_is(observed,
                                   named=f"tools/call {DONT_CARE_TOOL}",
                                   kind=SpanKind.CLIENT,
                                   carrying={MCP_METHOD_NAME: "tools/call",
                                             GEN_AI_TOOL_NAME: DONT_CARE_TOOL})
        )


@pytest.mark.component
def test_a_tool_call_is_made_inside_the_span_that_asked_for_it(
    running_double: RunningDouble
) -> None:
    # Opened on the calling thread rather than on the client's own loop. The
    # loop's thread has no idea which agent asked, and a span opened there
    # would start a trace of its own - every tool call an orphan.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _asking_while_observed(running_double, observed, DONT_CARE_TOOL,
                                           inside="some-agent")
        ) \
        .then(
            _the_tool_call_was_made_under(observed, "some-agent")
        )


@pytest.mark.component
def test_a_refused_tool_call_is_an_error_span_naming_what_was_raised(
    running_double: RunningDouble
) -> None:
    # The class, not the message: which of the ways a call can fail this was
    # is what a reader of a trace filters on.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            attempting(
                lambda: _asking_while_observed(running_double, observed, "refuse")
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(McpToolError),
                _the_tool_call_failed_with(observed, "McpToolError")
            )
        )


@pytest.mark.component
def test_a_tool_call_refused_as_a_lost_run_is_an_error_span_and_is_measured(
    running_double: RunningDouble
) -> None:
    # The walk stops on it rather than handling it, and the call was made all
    # the same: what it said and how long it took are the trace's to keep.
    some_seconds_taken = 0.25

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            attempting(
                lambda: _asking_while_observed(running_double, observed, "refuse_as_lost_run",
                                               clock=a_clock_reading(0.0, some_seconds_taken)),
                even=RunLost
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(RunLost),
                _the_tool_call_failed_with(observed, "RunLost"),
                _one_duration_of(observed, some_seconds_taken, for_tool="refuse_as_lost_run")
            )
        )


@pytest.mark.component
def test_a_tool_call_is_measured_for_how_long_it_took(
    running_double: RunningDouble
) -> None:
    # On an injected clock, so the duration is exact rather than whatever the
    # double happened to take.
    some_seconds_taken = 0.25

    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _asking_while_observed(running_double, observed, DONT_CARE_TOOL,
                                           clock=a_clock_reading(0.0, some_seconds_taken))
        ) \
        .then(
            _one_duration_of(observed, some_seconds_taken, for_tool=DONT_CARE_TOOL)
        )


@pytest.mark.component
def test_the_server_answers_inside_the_callers_trace(
    running_double: RunningDouble
) -> None:
    # The whole reason the context travels in `_meta`. The server's span is a
    # child of the client's, in the caller's trace - so what a server did, and
    # every line it logged doing it, is found from the walk that asked.
    Scenario() \
        .given(
            observed := observing()
        ) \
        .when(
            lambda: _asking_while_observed(running_double, observed, "the_trace_i_am_in")
        ) \
        .then(
            _the_server_answered_under_the_client_span(observed)
        )


@pytest.mark.component
def test_the_sdks_span_sits_under_the_call_and_the_server_answers_in_the_callers_trace(
    running_double: RunningDouble
) -> None:
    # Where a process has an SDK of its own - a worker's does - the MCP SDK
    # traces the request it sends too, and writes its own span's context into
    # the call's `_meta` over the call's. Its span is the call's child only
    # where the client sends from the caller's context; sent from its loop's
    # own, it is the root of a trace of its own, and so is everything the
    # server does - its spans and every line it logs.
    Scenario() \
        .when(
            lambda: asked_from_a_traced_process(running_double.url, "the_trace_i_am_in")
        ) \
        .then(all_of(
            _the_sdks_span_is_the_calls_child("the_trace_i_am_in"),
            _the_server_answered_under_the_sdks_span("the_trace_i_am_in")
        ))


@pytest.mark.component
def test_a_session_that_could_not_be_opened_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Every attempt, each naming where it was aimed: a server that is down and
    # a client pointed at the wrong address look identical from the caller's
    # side, and the address is what tells them apart.
    Scenario() \
        .when(
            attempting(_asking_a_client_at(NOTHING_IS_LISTENING_HERE))
        ) \
        .then(
            _every_attempt_to_open_a_session_was_logged(caplog, NOTHING_IS_LISTENING_HERE)
        )


@pytest.mark.component
def test_a_session_that_dropped_once_opened_is_logged_as_lost(
    a_double_of_its_own: RunningDouble,
    caplog: pytest.LogCaptureFixture
) -> None:
    # Not as one that could not be opened, which sends a reader to the address
    # and the order things started in. This one was open: the server was there,
    # and went.
    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking(a_double_of_its_own, _asking_either_side_of_a_stop(a_double_of_its_own))
        ) \
        .then(
            one_record_was_logged(caplog, "mcp_transport.session", logging.WARNING,
                                  "session lost", values={"url": a_double_of_its_own.url},
                                  failure=ExceptionGroup)
        )


@pytest.mark.component
def test_a_call_asked_again_over_a_new_session_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Recovered from, usually - a restarted server, an idle timeout - and so
    # never seen by the walk. Which is exactly why it is said here: a server
    # restarting every few minutes is otherwise invisible.
    Scenario() \
        .when(
            attempting(_asking_a_client_at(NOTHING_IS_LISTENING_HERE))
        ) \
        .then(
            one_record_was_logged(caplog, "mcp_transport.client", logging.WARNING,
                                  "asking for a tool call again over a new session",
                                  values={"tool": DONT_CARE_TOOL},
                                  failure=McpUnreachable)
        )


@pytest.mark.component
def test_an_answered_call_is_filed_once_by_its_tool_its_arguments_and_its_answer(
    running_double: RunningDouble
) -> None:
    # Filed as the tool answered, in the names it was asked by: whoever reads
    # the log later has the call itself, and not one caller's reading of it.
    receipts = _receipts_nobody_reads()
    no_time_at_all = 0.0

    Scenario() \
        .given(running_double) \
        .when(
            _asking_filing_with(running_double, receipts, lambda client: client.call(
                A_TOOL_ASKED_WITH_AN_ARGUMENT, SOMETHING.validate_python, asking=Asking.READ,
                seconds=no_time_at_all
            ))
        ) \
        .then(
            _the_calls_filed_were(receipts, [
                call(A_TOOL_ASKED_WITH_AN_ARGUMENT, {"seconds": no_time_at_all},
                     WHAT_THAT_TOOL_ANSWERS)
            ])
        )


@pytest.mark.component
def test_an_answer_its_caller_cannot_read_is_filed_as_it_was_answered(
    running_double: RunningDouble
) -> None:
    # The tool answered, and what it said is the whole account of why the caller
    # then failed.
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(running_double) \
        .when(
            attempting(_asking_filing_with(running_double, receipts, lambda client: client.call(
                DONT_CARE_TOOL, A_COUNT.validate_python, asking=Asking.READ
            )))
        ) \
        .then(all_of(
            an_error_was_raised(ValidationError),
            _the_calls_filed_were(receipts, [call(DONT_CARE_TOOL, {}, ["something"])])
        ))


@pytest.mark.component
def test_a_call_answered_over_a_new_session_is_filed_once(
    a_double_of_its_own: RunningDouble
) -> None:
    # The second call is asked twice, the first asking over a session the restart
    # ended, and is one call all the same: a row for each asking would say the
    # tool was asked a third question.
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(a_double_of_its_own) \
        .when(
            _asking_filing_with(a_double_of_its_own, receipts,
                                _asking_either_side_of_a_restart(a_double_of_its_own))
        ) \
        .then(
            _the_calls_filed_were(receipts, [call(DONT_CARE_TOOL, {}, ["something"]),
                                             call(DONT_CARE_TOOL, {}, ["something"])])
        )


@pytest.mark.component
def test_a_call_the_tool_refused_is_not_filed(running_double: RunningDouble) -> None:
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(running_double) \
        .when(
            _asking_filing_with(running_double, receipts, _failing_at("refuse"))
        ) \
        .then(all_of(
            _what_was_raised_was(McpToolError),
            _the_calls_filed_were(receipts, [])
        ))


@pytest.mark.component
def test_a_call_to_a_server_out_of_reach_is_not_filed() -> None:
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(NOTHING_IS_LISTENING_HERE) \
        .when(
            attempting(_asking_a_client_at(NOTHING_IS_LISTENING_HERE, receipts))
        ) \
        .then(all_of(
            an_error_was_raised(McpUnreachable),
            _the_calls_filed_were(receipts, [])
        ))


@pytest.mark.component
def test_a_call_lost_after_it_was_sent_is_not_filed(running_double: RunningDouble) -> None:
    # Nothing came back to keep. That it may have been carried out is said on
    # the action's row, which holds the plan it was sent with.
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(running_double) \
        .when(
            _asking_with_no_patience(running_double, STALLING_TOOL, ITS_FIRST_ASKING,
                                     _stalling_once_only_and_counting(running_double),
                                     receipts=receipts)
        ) \
        .then(all_of(
            _what_was_raised_was(LostAfterSending),
            _the_calls_filed_were(receipts, [])
        ))


@pytest.mark.component
def test_a_list_of_the_tools_is_not_filed(running_double: RunningDouble) -> None:
    # What a server serves is asked as an agent is built its offer, and is in
    # the model's own request: no question about the incident was asked.
    receipts = _receipts_nobody_reads()

    Scenario() \
        .given(running_double) \
        .when(
            _asking_filing_with(running_double, receipts, lambda client: client.list_tools())
        ) \
        .then(
            _the_calls_filed_were(receipts, [])
        )


@pytest.mark.component
def test_a_receipt_refused_because_the_run_was_lost_stops_the_call(
    running_double: RunningDouble
) -> None:
    # The tool answered and another claim walks the incident now: whoever asked
    # is to stop, and an answer handed back would have it carry on.
    the_run_lost = RunLost("dont care why")
    receipts = _receipts_nobody_reads()
    receipts.keep.side_effect = the_run_lost

    Scenario() \
        .given(running_double) \
        .when(
            attempting(_asking_filing_with(running_double, receipts, _asking_once), even=RunLost)
        ) \
        .then(
            the_same_error_reached_the_caller(the_run_lost)
        )


def _receipts_nobody_reads() -> Any:
    """What keeps the calls' receipts, for a client whose case does not read
    them - and for the cases that do, what was asked of it."""
    return create_autospec(Receipts, instance=True)


def _the_calls_filed_were(receipts: Any, expected: list[Any]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if receipts.keep.call_args_list != expected:
            raise AssertionError(f"Expected the calls filed to be {expected}, got "
                                 f"{receipts.keep.call_args_list}.")

        return True

    return assertion


def _the_tools_listed_are(expected: list[str]) -> Assertion[list[Tool]]:
    def assertion(listed: list[Tool]) -> bool:
        names = [tool.name for tool in listed]

        if names != expected:
            raise AssertionError(f"Expected the server's tools listed as {expected}, "
                                 f"got {names}.")

        return True

    return assertion


def _the_tool_listed_requires(name: str, required: list[str]) -> Assertion[list[Tool]]:
    def assertion(listed: list[Tool]) -> bool:
        declared = _the_tool_named(listed, name).input_schema.get("required")

        if declared != required:
            raise AssertionError(
                f"Expected [{name}] to require {required}, got {declared}."
            )

        return True

    return assertion


def _the_tool_listed_is_described(name: str, words: str) -> Assertion[list[Tool]]:
    def assertion(listed: list[Tool]) -> bool:
        described = _the_tool_named(listed, name).description or ""

        if words not in described:
            raise AssertionError(f"Expected [{name}] described with [{words}], got "
                                 f"[{described}].")

        return True

    return assertion


def _the_tool_named(listed: list[Tool], name: str) -> Tool:
    found = [tool for tool in listed if tool.name == name]

    if len(found) != 1:
        raise AssertionError(f"Expected one tool named [{name}], got {len(found)}.")

    return found[0]


def _every_attempt_to_open_a_session_was_logged(caplog: pytest.LogCaptureFixture,
                                                url: str) -> Assertion[Any]:
    """At least one attempt said, and every one that was said naming `url`.

    Not exactly one: a call opens a session, finds it failed, and opens another
    before it gives up - and how many attempts that is belongs to the retry,
    not to what each attempt says.
    """
    def assertion(_raised: Any) -> bool:
        said = [
            record for record in caplog.records
            if record.name == "mcp_transport.session"
            and record.levelno == logging.WARNING
            and record.getMessage() == "session could not be opened"
        ]
        aimed_at = [getattr(record, "url", None) for record in said]

        if not said or set(aimed_at) != {url}:
            raise AssertionError(
                f"Expected every attempt to open a session to be logged as a warning "
                f"naming [{url}], and the attempts logged named {aimed_at}."
            )

        return True

    return assertion


class _Attempt(NamedTuple):
    """What a call produced - an answer, or what was raised instead.

    Both, because the tests that expect a failure also ask what the client could
    still do afterwards, and an exception escaping `when` would take the rest of
    the step with it.
    """

    answer: object = None
    raised: BaseException | None = None
    asked: int | None = None


def _refusing_once_and_counting(client: McpClient) -> _Attempt:
    try:
        client.call("refuse", SOMETHING.validate_python, asking=Asking.READ)
    except (Exception, RunLost) as refusal:
        return _Attempt(
            raised=refusal,
            asked=client.call("times_refused", A_COUNT.validate_python, asking=Asking.READ)
        )

    return _Attempt(asked=client.call("times_refused", A_COUNT.validate_python, asking=Asking.READ))


def _refusing_without_a_word(client: McpClient) -> _Attempt:
    try:
        client.call("refuse_without_a_word", SOMETHING.validate_python, asking=Asking.READ)
    except Exception as refusal:
        return _Attempt(raised=refusal)

    return _Attempt()


def _failing_at(tool: str) -> Callable[[McpClient], _Attempt]:
    """`tool`, asked as a read, and what it raised."""
    def asking(client: McpClient) -> _Attempt:
        try:
            client.call(tool, SOMETHING.validate_python, asking=Asking.READ)
        except Exception as failure:
            return _Attempt(raised=failure)

        return _Attempt()

    return asking


def _refusing_as_a_lost_run_and_counting(client: McpClient) -> _Attempt:
    try:
        client.call("refuse_as_lost_run", SOMETHING.validate_python, asking=Asking.READ)
    except (Exception, RunLost) as refusal:
        return _Attempt(
            raised=refusal,
            asked=client.call("times_refused", A_COUNT.validate_python, asking=Asking.READ)
        )

    return _Attempt(asked=client.call("times_refused", A_COUNT.validate_python, asking=Asking.READ))


def _the_fence_sent(client: McpClient) -> object:
    return client.call("the_fence_i_was_sent", A_FENCE_HEARD.validate_python, asking=Asking.READ)


def _the_fence_sent_while_holding(holding: Holding, held: Fence, client: McpClient) -> object:
    with holding.of(held, incident_id=DONT_CARE_INCIDENT_ID):
        return _the_fence_sent(client)


def _the_action_sent(client: McpClient) -> object:
    return client.call("the_action_i_was_sent", AN_ACTION_HEARD.validate_python, asking=Asking.READ)


def _the_action_sent_while_acting_for(holding: Holding,
                                      action_id: str,
                                      client: McpClient) -> object:
    with holding.acting_for(action_id):
        return _the_action_sent(client)


def _asking_while_holding[T](double: RunningDouble,
                             holding: Holding,
                             held: Fence,
                             ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """`_asking`, with `held` held by the process for the length of the call."""
    def step() -> T:
        with (
            McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                      answered_within=PATIENT_PAST_ANY_CALL_HERE,
                      holding=holding,
                      receipts=_receipts_nobody_reads()) as client,
            holding.of(held, incident_id=DONT_CARE_INCIDENT_ID)
        ):
            return ask(client)

    return step


def _asking_holding[T](double: RunningDouble,
                       holding: Holding | None,
                       ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """`_asking`, by a client handed `holding` - or handed none."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE,
                       holding=holding,
                       receipts=_receipts_nobody_reads()) as client:
            return ask(client)

    return step


def _refusing_then_asking_something_else(client: McpClient) -> _Attempt:
    with suppress(McpToolError):
        client.call("refuse", SOMETHING.validate_python, asking=Asking.READ)

    return _Attempt(answer=client.call(DONT_CARE_TOOL, SOMETHING.validate_python,
                                       asking=Asking.READ))


def _asking_either_side_of_a_restart(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    def both_calls(client: McpClient) -> _Attempt:
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        double.restart()

        return _Attempt(answer=client.call(DONT_CARE_TOOL, SOMETHING.validate_python,
                                           asking=Asking.READ))

    return both_calls


def _asking_either_side_of_a_stop(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    """A read answered over the session it opened, and one more asked once the
    server is gone. A read is sent without a ping, so it is what finds out."""
    def both_calls(client: McpClient) -> _Attempt:
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        double.stop()

        try:
            client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        except McpUnreachable as failure:
            return _Attempt(raised=failure)

        return _Attempt()

    return both_calls


def _asking[T](double: RunningDouble,
               ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """One client to the double, held for one `when` and closed after it."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE,
                       holding=None,
                       receipts=_receipts_nobody_reads()) as client:
            return ask(client)

    return step


def _asking_filing_with[T](double: RunningDouble,
                           receipts: Receipts,
                           ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """`_asking`, by a client handing what was answered to `receipts`."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE,
                       holding=None, receipts=receipts) as client:
            return ask(client)

    return step


class _AskedOnceClosed(NamedTuple):
    """What asking a closed client raised, and what Python warned of meanwhile."""

    raised: Exception | None
    warned: list[str]


def _asking_a_closed_client(double: RunningDouble,
                            asked: Callable[[McpClient], object]
                            ) -> Callable[[], _AskedOnceClosed]:
    def step() -> _AskedOnceClosed:
        client = McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                           answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                           receipts=_receipts_nobody_reads())
        client.close()
        gc.collect()  # what earlier cases left is warned of here, and not below

        with warnings.catch_warnings(record=True) as warned:
            warnings.simplefilter("always")
            raised = attempting(lambda: asked(client))()
            gc.collect()  # a coroutine nobody awaited is warned of as it is collected

        return _AskedOnceClosed(raised, [str(warning.message) for warning in warned
                                         if issubclass(warning.category, RuntimeWarning)])

    return step


def _the_refusal_was(expected: type[Exception]) -> Assertion[_AskedOnceClosed]:
    def assertion(asked: _AskedOnceClosed) -> bool:
        return an_error_was_raised(expected)(asked.raised)

    return assertion


def _no_coroutine_was_left_unawaited() -> Assertion[_AskedOnceClosed]:
    def assertion(asked: _AskedOnceClosed) -> bool:
        if asked.warned:
            raise AssertionError(
                f"Expected no coroutine left unawaited when a closed client was asked, and "
                f"Python warned {asked.warned}."
            )

        return True

    return assertion


def _asking_a_client_at(url: str,
                        receipts: Receipts | None = None) -> Callable[[], object]:
    def step() -> object:
        with McpClient(url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=receipts or _receipts_nobody_reads()) as client:
            return client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)

    return step


def _asking_once_only_a_client_at(url: str) -> Callable[[], object]:
    def step() -> object:
        with McpClient(url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads()) as client:
            return client.call(DONT_CARE_TOOL, SOMETHING.validate_python,
                               asking=Asking.CHANGE_ASKED_ONCE)

    return step


def _asking_with_no_patience[T](double: RunningDouble,
                                tool: str,
                                askings: frozenset[WhichAsking],
                                ask: Callable[[McpClient], T],
                                *,
                                receipts: Receipts | None = None) -> Callable[[], T]:
    """`_asking`, by a client that takes the askings in `askings` of a call to
    `tool` to be lost once each has waited `SOON_ENOUGH_TO_GIVE_UP` for its
    answer - and waits as `_asking`'s does for everything else, so the asking a
    case stalls on is the only one that can meet the short bound."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=receipts or _receipts_nobody_reads(),
                       answered_within_for=_giving_up_soon_on(tool, askings)) as client:
            return ask(client)

    return step


def _giving_up_soon_on(tool: str, askings: frozenset[WhichAsking]) -> AskingBound:
    """`SOON_ENOUGH_TO_GIVE_UP` for the askings in `askings` of a call to
    `tool`, and `PATIENT_PAST_ANY_CALL_HERE` for every other."""
    def waits(name: str, which: WhichAsking) -> float:
        if name == tool and which in askings:
            return SOON_ENOUGH_TO_GIVE_UP

        return PATIENT_PAST_ANY_CALL_HERE

    return waits


def _asking_bounded_by_and_told_to_wait_longer[T](
    double: RunningDouble,
    ask: Callable[[McpClient], T]
) -> Callable[[], T]:
    """`_asking`, by a client built with `SOON_ENOUGH_TO_GIVE_UP` as its bound
    and told every asking may wait `PATIENT_PAST_ANY_CALL_HERE`."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=SOON_ENOUGH_TO_GIVE_UP, holding=None,
                       receipts=_receipts_nobody_reads(),
                       answered_within_for=lambda _, __: PATIENT_PAST_ANY_CALL_HERE) as client:
            return ask(client)

    return step


def _asking_with_no_patience_for_a_ping[T](double: RunningDouble,
                                           ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """`_asking`, by a client that takes a held session to be gone once the ping
    before a change asked once has waited `SOON_ENOUGH_TO_GIVE_UP` - a ping over
    a session whose server has gone is never answered, refused or not."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads(),
                       pinged_within=SOON_ENOUGH_TO_GIVE_UP) as client:
            return ask(client)

    return step


def _asking_with_no_patience_for_what_is_not_a_call(
    double: RunningDouble,
    ask: Callable[[McpClient], object]
) -> Callable[[], _Attempt]:
    """`ask` made on a daemon thread, by a client whose every request that is
    not a tool call - the handshake, a list of tools - is given up once it has
    waited `SOON_ENOUGH_TO_GIVE_UP`, and which waits for a tool's answer past
    anything here."""
    def step() -> _Attempt:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads(),
                       not_a_call_within=SOON_ENOUGH_TO_GIVE_UP) as client:
            return _on_a_daemon_thread(lambda: ask(client))

    return step


def _asking_once(client: McpClient) -> object:
    """`DONT_CARE_TOOL`, asked as a read."""
    return client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)


def _listing(client: McpClient) -> object:
    """Every tool the server lists."""
    return client.list_tools()


def _counting_once_only_after_a_ping_held(double: RunningDouble) -> Callable[[McpClient], _Attempt]:
    """A session opened, the double told to hold the next ping it is sent for
    `LONGER_THAN_GIVING_UP_SHORTER_THAN_THE_DEFAULT_PING`, and `COUNTING_TOOL`
    asked as a call not to be asked twice - which pings first."""
    def asking(client: McpClient) -> _Attempt:
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        double.hold_the_next(A_PING, times=1,
                             seconds=LONGER_THAN_GIVING_UP_SHORTER_THAN_THE_DEFAULT_PING)

        try:
            return _Attempt(answer=client.call(COUNTING_TOOL, A_COUNT.validate_python,
                                               asking=Asking.CHANGE_ASKED_ONCE))
        except Exception as failed:
            return _Attempt(raised=failed)

    return asking


def _asking_bounded_only_by[T](double: RunningDouble,
                               seconds: float,
                               ask: Callable[[McpClient], T]) -> Callable[[], T]:
    """`_asking`, by a client given `seconds` as its bound and nothing else - as
    every tier builds its own."""
    def step() -> T:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=seconds, holding=None,
                       receipts=_receipts_nobody_reads()) as client:
            return ask(client)

    return step


def _counting_once_only_either_side_of_a_restart(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    """One asking over a session, the server restarted beneath it, and one more
    over the session the client still holds - neither to be asked twice."""
    def both_askings(client: McpClient) -> _Attempt:
        client.call(COUNTING_TOOL, A_COUNT.validate_python, asking=Asking.CHANGE_ASKED_ONCE)
        double.restart()

        try:
            return _Attempt(answer=client.call(COUNTING_TOOL, A_COUNT.validate_python,
                                               asking=Asking.CHANGE_ASKED_ONCE))
        except Exception as failed:
            return _Attempt(raised=failed)

    return both_askings


def _counting_once_only_over_a_session_forgotten_after_its_ping(client: McpClient) -> _Attempt:
    """The server told to forget the session its next ping is answered over,
    and one asking not to be asked twice - which pings first, over the session
    the client holds."""
    client.call(FORGETTING_AFTER_A_PING_TOOL, SOMETHING.validate_python, asking=Asking.READ)

    try:
        return _Attempt(answer=client.call(COUNTING_TOOL, A_COUNT.validate_python,
                                           asking=Asking.CHANGE_ASKED_ONCE))
    except Exception as failed:
        return _Attempt(raised=failed)


def _times_stalled_on(double: RunningDouble) -> int:
    """How many askings of `STALLING_TOOL` the double counted, asked by a client
    of its own that waits past any answer here - so a slow count is an answer,
    never a failure of the case it is counted for."""
    with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                   answered_within=PATIENT_PAST_ANY_CALL_HERE,
                   holding=None,
                   receipts=_receipts_nobody_reads()) as counting:
        return counting.call("times_stalled", A_COUNT.validate_python, asking=Asking.READ)


def _on_a_daemon_thread(call: Callable[[], object]) -> _Attempt:
    """`call` made on a daemon thread, and waited for no longer than
    `LONG_ENOUGH_TO_HAVE_COME_BACK` - for `_closing_while_a_call_is_in_flight`'s
    reason: a client that strands a stalled call fails the case, rather than
    holding the test thread, and the suite, for ever."""
    answered: queue.Queue[_Attempt] = queue.Queue()

    def call_and_report() -> None:
        try:
            answered.put(_Attempt(answer=call()))
        except (Exception, RunLost) as failed:
            answered.put(_Attempt(raised=failed))

    threading.Thread(target=call_and_report, daemon=True).start()

    try:
        return answered.get(timeout=LONG_ENOUGH_TO_HAVE_COME_BACK)
    except Empty:
        raise AssertionError("The stalled call never came back: it was stranded.") from None


def _stalling_once_only_and_counting(double: RunningDouble) -> Callable[[McpClient], _Attempt]:
    def stalling(client: McpClient) -> _Attempt:
        attempt = _on_a_daemon_thread(lambda: client.call(
            STALLING_TOOL, SOMETHING.validate_python, asking=Asking.CHANGE_ASKED_ONCE,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

        return attempt._replace(asked=_times_stalled_on(double))

    return stalling


def _stalling_and_counting(double: RunningDouble,
                           kind: Asking = Asking.CHANGE) -> Callable[[McpClient], _Attempt]:
    """`STALLING_TOOL` asked as `kind` of call - a change that may be asked
    again, unless a case names a read - with how many askings the double
    counted."""
    def stalling(client: McpClient) -> _Attempt:
        attempt = _on_a_daemon_thread(lambda: client.call(
            STALLING_TOOL, SOMETHING.validate_python, asking=kind,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

        return attempt._replace(asked=_times_stalled_on(double))

    return stalling


def _refused_after_a_stall(tool: str) -> Callable[[McpClient], _Attempt]:
    """`tool` asked once, as a change that may be asked again: its first asking
    stalls past what the client waits, and its second is refused."""
    def asking(client: McpClient) -> _Attempt:
        return _on_a_daemon_thread(lambda: client.call(
            tool, SOMETHING.validate_python, asking=Asking.CHANGE,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

    return asking


def _times_asked_stalling_first_on(double: RunningDouble) -> int:
    """How many askings the double's tools that stall at the first counted,
    asked as `_times_stalled_on` asks."""
    with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                   answered_within=PATIENT_PAST_ANY_CALL_HERE,
                   holding=None,
                   receipts=_receipts_nobody_reads()) as counting:
        return counting.call("times_asked_stalling_first", A_COUNT.validate_python,
                             asking=Asking.READ)


def _asked_after_a_stall_and_counting(double: RunningDouble,
                                      tool: str) -> Callable[[McpClient], _Attempt]:
    """`tool` asked once, as a change that may be asked again: its first asking
    stalls past what the client waits, and its second is answered or refused -
    with how many askings the double counted."""
    def asking(client: McpClient) -> _Attempt:
        attempt = _on_a_daemon_thread(lambda: client.call(
            tool, SOMETHING.validate_python, asking=Asking.CHANGE,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

        return attempt._replace(asked=_times_asked_stalling_first_on(double))

    return asking


def _stalling_after_a_restart_and_counting(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    """A session opened, the server restarted beneath it, and `STALLING_TOOL`
    asked over it as a change that may be asked again: turned away there, and
    asked again over a new session where it stalls."""
    def asking(client: McpClient) -> _Attempt:
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        double.restart()
        attempt = _on_a_daemon_thread(lambda: client.call(
            STALLING_TOOL, SOMETHING.validate_python, asking=Asking.CHANGE,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

        return attempt._replace(asked=_times_stalled_on(double))

    return asking


def _stalling_once_only_over_a_session_forgotten(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    """The server told to forget the session its next ping is answered over, and
    `STALLING_TOOL` asked as a call not to be asked twice: its ping answered,
    the call turned away over the forgotten session, and asked again over a new
    one where it stalls."""
    def asking(client: McpClient) -> _Attempt:
        client.call(FORGETTING_AFTER_A_PING_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        attempt = _on_a_daemon_thread(lambda: client.call(
            STALLING_TOOL, SOMETHING.validate_python, asking=Asking.CHANGE_ASKED_ONCE,
            seconds=LONGER_THAN_THE_TEST_WILL_WAIT
        ))

        return attempt._replace(asked=_times_stalled_on(double))

    return asking


def _asking_a_server_that_ends_on_being_asked(client: McpClient) -> _Attempt:
    """`ENDING_THE_SERVER_TOOL` asked as a change that may be asked again: its
    server is gone the moment it has the asking, so the second asking finds no
    server."""
    return _on_a_daemon_thread(lambda: client.call(ENDING_THE_SERVER_TOOL,
                                                   SOMETHING.validate_python,
                                                   asking=Asking.CHANGE))


def _asking_once_only_after_the_server_stopped(
    double: RunningDouble
) -> Callable[[McpClient], _Attempt]:
    """One asking over a session, the server stopped beneath it, and one more
    over the session the client still holds - not to be asked twice."""
    def both_askings(client: McpClient) -> _Attempt:
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        double.stop()

        try:
            return _Attempt(answer=client.call(DONT_CARE_TOOL, SOMETHING.validate_python,
                                               asking=Asking.CHANGE_ASKED_ONCE))
        except Exception as failed:
            return _Attempt(raised=failed)

    return both_askings


class _HttpClientsOpened:
    """Every HTTP client a held session was opened over: each as the
    transport's own `an_http_client_waiting` builds it, what it was asked to
    wait, and every request it carried."""

    def __init__(self) -> None:
        self.waiting: list[float] = []
        self.clients: list[httpx2.AsyncClient] = []
        self.carried: list[str] = []

    def __call__(self, answered_within: float) -> httpx2.AsyncClient:
        self.waiting.append(answered_within)
        http_client = an_http_client_waiting(answered_within)
        http_client.event_hooks = {"request": [self._carrying], "response": []}
        self.clients.append(http_client)

        return http_client

    async def _carrying(self, request: httpx2.Request) -> None:
        self.carried.append(str(request.url))


def _asking_over(double: RunningDouble,
                 opened: _HttpClientsOpened,
                 tool: str) -> Callable[[], object]:
    """One call, by a client whose sessions are opened over what `opened`
    builds, closed once it is answered."""
    def step() -> object:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads(),
                       http_client_waiting=opened) as client:
            return client.call(tool, SOMETHING.validate_python, asking=Asking.READ)

    return step


def _asking_over_with_more_patience_for_what_is_not_a_call(
    double: RunningDouble,
    opened: _HttpClientsOpened,
    tool: str
) -> Callable[[], object]:
    """`_asking_over`, by a client whose bound for everything that is not a
    call, `MORE_PATIENT_THAN_ANY_CALL_HERE`, is longer than its call bound."""
    def step() -> object:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads(),
                       not_a_call_within=MORE_PATIENT_THAN_ANY_CALL_HERE,
                       http_client_waiting=opened) as client:
            return client.call(tool, SOMETHING.validate_python, asking=Asking.READ)

    return step


def _one_was_opened_waiting(opened: _HttpClientsOpened, seconds: float) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if opened.waiting != [seconds]:
            raise AssertionError(
                f"Expected one HTTP client opened, waiting [{seconds}]s to read, and the "
                f"ones opened were asked to wait {opened.waiting}."
            )

        return True

    return assertion


def _the_session_travelled_over_it(opened: _HttpClientsOpened, url: str) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if not opened.carried or set(opened.carried) != {url}:
            raise AssertionError(
                f"Expected the session's requests carried to [{url}] over the HTTP client "
                f"opened for it, and it carried {opened.carried}."
            )

        return True

    return assertion


def _it_was_closed_with_the_client(opened: _HttpClientsOpened) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        still_open = [http_client for http_client in opened.clients if not http_client.is_closed]

        if still_open:
            raise AssertionError(
                f"Expected every HTTP client opened closed with the client, and "
                f"{len(still_open)} of {len(opened.clients)} were still open."
            )

        return True

    return assertion


def _the_count_is(expected: int) -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        if attempt.raised is not None:
            raise AssertionError(
                f"Expected the server to count [{expected}], but {attempt.raised!r} was raised."
            )

        if attempt.answer != expected:
            raise AssertionError(
                f"Expected the server to count [{expected}], it counted [{attempt.answer}]."
            )

        return True

    return assertion


def _asking_from_inside_a_loop(double: RunningDouble, tool: str) -> Callable[[], _Attempt]:
    """The same call, made from inside a running event loop."""
    async def from_inside_a_loop(client: McpClient) -> _Attempt:
        return _Attempt(answer=client.call(tool, SOMETHING.validate_python, asking=Asking.READ))

    def step() -> _Attempt:
        with McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE,
                       holding=None,
                       receipts=_receipts_nobody_reads()) as client:
            return asyncio.run(from_inside_a_loop(client))

    return step


def _every_call_answered(expected: list[str], times: int) -> Assertion[list[list[str]]]:
    def assertion(answers: list[list[str]]) -> bool:
        if answers != [expected] * times:
            raise AssertionError(
                f"Expected {times} answers of {expected}, got {answers}."
            )

        return True

    return assertion


def _the_answer_is(expected: list[str]) -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        if attempt.raised is not None:
            raise AssertionError(
                f"Expected the answer {expected}, but {attempt.raised!r} was raised."
            )

        if attempt.answer != expected:
            raise AssertionError(
                f"Expected the answer {expected}, got {attempt.answer}."
            )

        return True

    return assertion


def _what_was_raised_was(expected: type[BaseException]) -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        if not isinstance(attempt.raised, expected):
            raise AssertionError(
                f"Expected {expected.__name__} to be raised, got {attempt.raised!r}."
            )

        return True

    return assertion


def _what_was_raised_was_the_sdk_s_timeout() -> Assertion[_Attempt]:
    """The SDK's own failure for an answer not come back in time: an `MCPError`
    whose code is MCP's request timeout (`mcp/shared/jsonrpc_dispatcher.py`,
    `send_request`)."""
    def assertion(attempt: _Attempt) -> bool:
        raised = attempt.raised

        if not isinstance(raised, MCPError) or raised.error.code != REQUEST_TIMEOUT:
            raise AssertionError(
                f"Expected the SDK's timeout raised - MCPError with code "
                f"[{REQUEST_TIMEOUT}] - got {raised!r}."
            )

        return True

    return assertion


def _what_was_raised_said(expected: str) -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        said = None if attempt.raised is None else str(attempt.raised)

        if said != expected:
            raise AssertionError(
                f"Expected the refusal to say [{expected}], and it said [{said}]."
            )

        return True

    return assertion


def _what_was_raised_was_not(
    excluded: type[BaseException]
) -> Assertion[_Attempt]:
    """The failure was not of the kind named."""
    def assertion(attempt: _Attempt) -> bool:
        if isinstance(attempt.raised, excluded):
            raise AssertionError(
                f"Expected the failure not to be a {excluded.__name__}, and it "
                f"was: {attempt.raised!r}."
            )

        return True

    return assertion


def _refused_as(expected: ChangeRefusalKind) -> Assertion[_Attempt]:
    """The tool's refusal came back, carrying the refusal it gave, of this kind."""
    def assertion(attempt: _Attempt) -> bool:
        refusal = _the_refusal_raised(attempt)

        if refusal is None or refusal.kind is not expected:
            raise AssertionError(
                f"Expected a {expected} refusal to be raised, got {attempt.raised!r}, "
                f"carrying {refusal!r}."
            )

        return True

    return assertion


def _not_refused_as(excluded: ChangeRefusalKind) -> Assertion[_Attempt]:
    """The failure was not a refusal of this kind.

    Needed beside the general case, because asserting a tool error alone cannot
    catch the failure that matters here: a transport reading every refusal as
    exhausted would pass every test above and would have the walk skip a
    candidate whenever a server was merely broken.
    """
    def assertion(attempt: _Attempt) -> bool:
        refusal = _the_refusal_raised(attempt)

        if refusal is not None and refusal.kind is excluded:
            raise AssertionError(
                f"Expected the failure not to be a {excluded} refusal, and it "
                f"was: {attempt.raised!r}."
            )

        return True

    return assertion


def _the_refusal_raised(attempt: _Attempt) -> ChangeRefusal | None:
    """The refusal the tool's error carried back, or `None` where what was
    raised carried none."""
    if isinstance(attempt.raised, McpToolError):
        return attempt.raised.refusal

    return None


def _the_tool_was_asked(times: int) -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        if attempt.asked != times:
            raise AssertionError(
                f"Expected the tool to have been asked {times} time(s), "
                f"the server counted {attempt.asked}."
            )

        return True

    return assertion


def _a_failure_came_back() -> Assertion[_Attempt]:
    def assertion(attempt: _Attempt) -> bool:
        if attempt.raised is None:
            raise AssertionError(
                f"Expected a failure to come back, the answer [{attempt.answer}] did."
            )

        return True

    return assertion


def _the_double_held(double: RunningDouble, method: str, times: int) -> Assertion[_Attempt]:
    """The double held `times` requests whose method is `method` - read off its
    control route, so reading it opens no session an armed hold could hold."""
    def assertion(_: _Attempt) -> bool:
        held = double.requests_held(method)

        if held != times:
            raise AssertionError(
                f"Expected the server to have held [{times}] [{method}] request(s), "
                f"it held [{held}]."
            )

        return True

    return assertion


def _the_double_held_some(double: RunningDouble, method: str) -> Assertion[_Attempt]:
    """The double held at least one request whose method is `method`."""
    def assertion(_: _Attempt) -> bool:
        held = double.requests_held(method)

        if held == 0:
            raise AssertionError(
                f"Expected the server to have held a [{method}] request, it held none."
            )

        return True

    return assertion


def _the_double_saw(double: RunningDouble, method: str, times: int) -> Assertion[_Attempt]:
    """The double was sent `times` requests whose method is `method`."""
    def assertion(_: _Attempt) -> bool:
        seen = double.requests_seen(method)

        if seen != times:
            raise AssertionError(
                f"Expected the server to have been sent [{times}] [{method}] request(s), "
                f"it was sent [{seen}]."
            )

        return True

    return assertion


def _closing_while_a_call_is_in_flight(
    double: RunningDouble
) -> Callable[[], _Attempt]:
    """Starts a call on another thread, then closes the client under it.

    The call is made on a daemon thread rather than through an executor, so that
    a client which does strand it fails this test instead of holding the whole
    suite open at interpreter exit.
    """
    def step() -> _Attempt:
        client = McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                           answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                           receipts=_receipts_nobody_reads())
        # Opened before the thread starts, so what the close races is a call
        # over a session rather than the opening of one.
        client.call(DONT_CARE_TOOL, SOMETHING.validate_python, asking=Asking.READ)
        answered: queue.Queue[_Attempt] = queue.Queue()

        def call_and_report() -> None:
            try:
                answered.put(_Attempt(answer=client.call(
                    "dawdle",
                    SOMETHING.validate_python,
                    asking=Asking.READ,
                    seconds=LONGER_THAN_THE_TEST_WILL_WAIT
                )))
            except Exception as failed:
                answered.put(_Attempt(raised=failed))

        threading.Thread(target=call_and_report, daemon=True).start()
        time.sleep(LONG_ENOUGH_TO_BE_IN_FLIGHT)
        client.close()

        try:
            return answered.get(timeout=LONG_ENOUGH_TO_HAVE_COME_BACK)
        except Empty:
            raise AssertionError(
                "The call in flight never came back: closing stranded it."
            ) from None

    return step


def _refusing_as_exhausted(client: McpClient) -> _Attempt:
    try:
        client.call("refuse_as_exhausted", SOMETHING.validate_python, asking=Asking.READ)
    except Exception as refusal:
        return _Attempt(raised=refusal)

    return _Attempt()


def _refusing_as_an_unreachable_platform(client: McpClient) -> _Attempt:
    try:
        client.call("refuse_as_unreachable_platform", SOMETHING.validate_python, asking=Asking.READ)
    except Exception as refusal:
        return _Attempt(raised=refusal)

    return _Attempt()


def _what_was_said_names(name: str) -> Assertion[_Attempt]:
    """`name` is in the words, for whoever reads the failure - the platform
    that went, or the tool whose answer was lost.

    Asserted separately from the type because the two carry different halves: the
    type is what a walk branches on, and the words are what a person reads. A
    name carried only by the type would leave the message saying something
    failed and not what.
    """
    def assertion(attempt: _Attempt) -> bool:
        if name not in str(attempt.raised):
            raise AssertionError(
                f"Expected the failure to name {name!r}, "
                f"and it said: {attempt.raised!r}."
            )

        return True

    return assertion


def _nothing_was_said_about_a_platform() -> Assertion[Exception | None]:
    """A server that was never reached names no platform, because none is known.

    The half that makes the claim above worth having. A transport that reported
    every unreachable thing the same way would satisfy every assertion about the
    platform and tell a walk that its four platform actions were gone when what
    was actually gone was the write server and all five with it.

    Takes what `attempting` yields - an `Exception | None` - rather than an
    `_Attempt`, because the step it judges is the one that points at a dead port
    and has no client to come back through.
    """
    def assertion(raised: Exception | None) -> bool:
        if PLATFORM in str(raised):
            raise AssertionError(
                f"Expected a server that could not be reached to name no "
                f"platform, and it said: {raised!r}."
            )

        return True

    return assertion


def _refusing_as_an_unreachable_platform_that_changed_something(
    client: McpClient
) -> _Attempt:
    try:
        client.call(
            "refuse_as_unreachable_platform_mid_action", SOMETHING.validate_python,
            asking=Asking.READ
        )
    except Exception as refusal:
        return _Attempt(raised=refusal)

    return _Attempt()


def _what_it_left_behind_is(expected: UndoDescriptor) -> Assertion[_Attempt]:
    """The descriptor arrived, and arrived as itself.

    Compared as a value rather than checked for presence, because the whole point
    of carrying it is that somebody can act on it: a descriptor that survived the
    crossing with a field lost would put back something other than what was
    changed, and would look right in every assertion short of this one.
    """
    def assertion(attempt: _Attempt) -> bool:
        refusal = _the_refusal_raised(attempt)
        carried = None if refusal is None else refusal.left_behind

        if carried != expected:
            raise AssertionError(
                f"Expected the failure to carry {expected!r} as what it left "
                f"behind, it carries {carried!r}."
            )

        return True

    return assertion


def _it_left_nothing_behind() -> Assertion[_Attempt]:
    """Nothing to put back, said as nothing rather than as an empty something.

    The half that keeps the claim above meaningful. A transport that invented a
    descriptor where none was sent would satisfy a presence check, and the walk
    would then record a change nobody made against an action that changed
    nothing.
    """
    def assertion(attempt: _Attempt) -> bool:
        refusal = _the_refusal_raised(attempt)
        carried = None if refusal is None else refusal.left_behind

        if carried is not None:
            raise AssertionError(
                f"Expected the failure to carry nothing to put back, it carries "
                f"{carried!r}."
            )

        return True

    return assertion


def _refusing_with(tool: str) -> Callable[[McpClient], _Attempt]:
    def ask(client: McpClient) -> _Attempt:
        try:
            client.call(tool, SOMETHING.validate_python, asking=Asking.READ)
        except Exception as refusal:
            return _Attempt(raised=refusal)

        return _Attempt()

    return ask


def _what_it_left_behind_is_known(*, expected: bool) -> Assertion[_Attempt]:
    """Whether the failure says it carries the whole of what it left behind - a
    tool error carrying no refusal said nothing, and so vouches for nothing."""
    def assertion(attempt: _Attempt) -> bool:
        if not isinstance(attempt.raised, McpToolError):
            raise AssertionError(
                f"Expected a tool's refusal, and what was raised was {attempt.raised!r}."
            )

        refusal = attempt.raised.refusal
        known = refusal is not None and refusal.left_behind_known

        if known is not expected:
            raise AssertionError(
                f"Expected the refusal to say what it left behind is "
                f"{'known' if expected else 'not known'}, and it carried "
                f"{refusal!r}: [{attempt.raised}]."
            )

        return True

    return assertion


def _its_change_is_said_performed(*, expected: bool) -> Assertion[_Attempt]:
    """Whether a changed-since refusal arrived saying the action's own change had
    landed before somebody overtook it."""
    def assertion(attempt: _Attempt) -> bool:
        refusal = _the_refusal_raised(attempt)

        if refusal is None or refusal.kind is not ChangeRefusalKind.CHANGED_SINCE:
            raise AssertionError(
                f"Expected a changed-since refusal, and what was raised was {attempt.raised!r}."
            )

        if refusal.performed is not expected:
            raise AssertionError(
                f"Expected the refusal to say the change was "
                f"{'performed' if expected else 'not performed'}, and it said "
                f"performed={refusal.performed}: [{attempt.raised}]."
            )

        return True

    return assertion


def _asking_while_observed(double: RunningDouble,
                           observed: Observed,
                           tool: str,
                           inside: str | None = None,
                           clock: Any = None) -> object:
    """One call through a client reporting to `observed`, inside a span if named.

    The client is told the test's tracer and meter, where it would otherwise
    take the process's own - which here is the API's no-op.
    """
    def ask() -> object:
        with _a_client_reporting_to(double, observed, clock) as client:
            return client.call(tool, lambda answer: answer, asking=Asking.READ)

    if inside is None:
        return ask()

    with observed.tracer.start_as_current_span(inside):
        return ask()


def _a_client_reporting_to(double: RunningDouble,
                           observed: Observed,
                           clock: Any) -> McpClient:
    if clock is None:
        return McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                         answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                         receipts=_receipts_nobody_reads(),
                         tracer=observed.tracer, meter=observed.meter)

    return McpClient(double.url, contract=THE_DOUBLE_SPEAKS,
                     answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                     receipts=_receipts_nobody_reads(),
                     tracer=observed.tracer, meter=observed.meter, clock=clock)


def _the_tool_call_span(observed: Observed) -> ReadableSpan:
    """The one span the client made - whichever other span the test opened around it."""
    calls = [span for span in observed.spans() if span.kind is SpanKind.CLIENT]

    if len(calls) != 1:
        raise AssertionError(
            f"Expected one tool-call span, and there were {len(calls)} among "
            f"{[span.name for span in observed.spans()]}."
        )

    return calls[0]


def _the_tool_call_span_is(observed: Observed,
                           named: str,
                           kind: SpanKind,
                           carrying: dict[str, str]) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        span = _the_tool_call_span(observed)
        carried = dict(span.attributes or {})
        wrong = {key: (wanted, carried.get(key))
                 for key, wanted in carrying.items() if carried.get(key) != wanted}

        if (span.name, span.kind) != (named, kind) or wrong:
            raise AssertionError(
                f"Expected a [{kind.name}] span named [{named}] carrying {carrying}, got a "
                f"[{span.kind.name}] span named [{span.name}] where {wrong} differed "
                f"(expected, got)."
            )

        return True

    return assertion


def _the_tool_call_was_made_under(observed: Observed, asked_by: str) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        call = _the_tool_call_span(observed)
        asking = [span for span in observed.spans() if span.name == asked_by]
        parent = call.parent.span_id if call.parent is not None else None

        if len(asking) != 1 or parent != the_context_of(asking[0]).span_id:
            raise AssertionError(
                f"Expected the tool call to be a child of [{asked_by}], and its parent "
                f"was [{parent}] among {[span.name for span in observed.spans()]}."
            )

        return True

    return assertion


def _the_tool_call_failed_with(observed: Observed,
                               error_type: str) -> Assertion[BaseException | None]:
    def assertion(_raised: BaseException | None) -> bool:
        span = _the_tool_call_span(observed)
        said = (span.status.status_code, (span.attributes or {}).get(ERROR_TYPE))

        if said != (StatusCode.ERROR, error_type):
            raise AssertionError(
                f"Expected the tool call's span to have failed with [{error_type}], "
                f"and it said {said}."
            )

        return True

    return assertion


def _one_duration_of(observed: Observed, seconds: float, for_tool: str) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        points = [
            point for point in observed.points_of(MCP_CLIENT_OPERATION_DURATION)
            if attributes_of(point).get(GEN_AI_TOOL_NAME) == for_tool
        ]

        if [(point.count, point.sum) for point in points] != [(1, seconds)]:
            raise AssertionError(
                f"Expected one call to [{for_tool}] measured at [{seconds}]s, and the "
                f"points were {[(point.count, point.sum) for point in points]}."
            )

        return True

    return assertion


def _the_server_answered_under_the_client_span(observed: Observed) -> Assertion[object]:
    """That the double's own span sat in the client's trace, as the client span's child."""
    def assertion(answer: object) -> bool:
        call = the_context_of(_the_tool_call_span(observed))
        expected = {"trace_id": format(call.trace_id, "032x"),
                    "parent_span_id": format(call.span_id, "016x")}

        if answer != expected:
            raise AssertionError(
                f"Expected the server to answer under the client's span {expected}, "
                f"and it said {answer}."
            )

        return True

    return assertion


def _the_call_and_the_sdks_span(asked: AskedTraced, tool: str) -> tuple[TracedSpan, TracedSpan]:
    """The client span the call made, and the one the SDK made for the request
    it sent: the two client spans named for calling `tool`, the call's named
    for it alone. The SDK's is told by what it says it sends, not by how it
    puts that."""
    called = f"{MCP_TOOLS_CALL_METHOD} {tool}"
    calling = [span for span in asked.spans
               if span.kind == SpanKind.CLIENT.name and span.name.endswith(called)]
    the_calls = [span for span in calling if span.name == called]
    the_sdks = [span for span in calling if span.name != called]

    if (len(the_calls), len(the_sdks)) != (1, 1):
        raise AssertionError(
            f"Expected two client spans for calling [{tool}], the call's and the SDK's, "
            f"and there were {[span.name for span in calling]} among "
            f"{[span.name for span in asked.spans]}."
        )

    return the_calls[0], the_sdks[0]


def _the_sdks_span_is_the_calls_child(tool: str) -> Assertion[AskedTraced]:
    def assertion(asked: AskedTraced) -> bool:
        call, sdks = _the_call_and_the_sdks_span(asked, tool)

        if (sdks.trace_id, sdks.parent_span_id) != (call.trace_id, call.span_id):
            raise AssertionError(
                f"Expected the SDK's span in trace [{call.trace_id}] under the call's "
                f"[{call.span_id}], and it was in [{sdks.trace_id}] under "
                f"[{sdks.parent_span_id or 'nothing'}]."
            )

        return True

    return assertion


def _the_server_answered_under_the_sdks_span(tool: str) -> Assertion[AskedTraced]:
    def assertion(asked: AskedTraced) -> bool:
        call, sdks = _the_call_and_the_sdks_span(asked, tool)
        expected = {"trace_id": call.trace_id, "parent_span_id": sdks.span_id}

        if asked.answer != expected:
            raise AssertionError(
                f"Expected the server to answer in the call's trace under the SDK's span "
                f"{expected}, and it said {asked.answer}."
            )

        return True

    return assertion


def _the_failure_of_a_client_speaking(contract: int,
                                      double: RunningDouble) -> Callable[[], str]:
    """What a client speaking `contract` says of the call it could not send."""
    def step() -> str:
        with McpClient(double.url, contract=contract,
                       answered_within=PATIENT_PAST_ANY_CALL_HERE, holding=None,
                       receipts=_receipts_nobody_reads()) as client:
            try:
                answered = client.call(DONT_CARE_TOOL, SOMETHING.validate_python,
                                       asking=Asking.READ)
            except McpUnreachable as failure:
                return str(failure)

        raise AssertionError(f"Expected no session to be had, and the call answered "
                             f"[{answered}].")

    return step


def _it_says_both_contracts(server_s: int, client_s: int) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if (f"speaks contract [{server_s}]" not in said
                or f"this process [{client_s}]" not in said):
            raise AssertionError(
                f"Expected the failure to say that the server speaks [{server_s}] and the "
                f"client [{client_s}], got [{said}]."
            )

        return True

    return assertion
