"""The real write tier, served over ports a case says the answers of.

Its tools, its fencing, its marks and its wire are the tier's own, and what its tools
change things through is stood in for at Argus's own ports - so nothing here names a
vendor, and a deployment that changes one leaves this suite as it is. What each adapter
does with what a port hands it is that adapter's suite's to say, and what the process
puts behind the ports its root's (`apps_test.component.test_write_mcp`).

One claim holds the tier's one run, `THE_RUN_HELD`; every other is a claim the run has
moved past. A change that lands therefore proves the client said which claim it acted
for, and said it so the server could read it.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Any, Final
from unittest.mock import Mock, create_autospec

from argus_testkit import as_handed
from cache_store import CacheStore
from code_host import CodeHostWrites
from core import Fence, Holding
from core.replay import Receipts
from deployment_platform import DeploymentPlatformWrites, ToldByItsMark, ToldByTheAccount
from flag_provider import FlagProviderWrites
from mcp_transport import WriteMcpEndpoint
from serving_testkit import LOOPBACK, served
from target_repository import RepositoryOf
from write_mcp_client import WriteMcpWait, WriteTier, write_mcp
from write_mcp_server import build_server

THE_RUN_HELD: Final = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
# A claim of the same run from before it was last taken back.
A_CLAIM_THE_RUN_MOVED_PAST: Final = Fence(run_id=THE_RUN_HELD.run_id,
                                          epoch=THE_RUN_HELD.epoch - 1)
# The action row a walk's changes are made for.
SOME_ACTION_ID: Final = "6f1c1d2e-0000-4000-8000-0000000000a1"

# Where a server is built to be served, which `served` says instead.
_DONT_CARE_PORT: Final = 8199
# The incident the run a call is made for walks, which nothing here reads.
_DONT_CARE_INCIDENT_ID: Final = "3cd00c42-6c21-4209-9d22-8f2f89455386"


@dataclass(frozen=True)
class AServedTier:
    """The tier, and the two ports its cases stand in for: the flag provider's and the
    deployment platform's, each answering nothing until a case says what."""

    endpoint: WriteMcpEndpoint
    flags: Mock
    platform: Mock

    def forgets(self) -> None:
        """Both ports as they started: answering nothing, and never asked."""
        for port in (self.flags, self.platform):
            port.reset_mock(return_value=True, side_effect=True)

    def asked[T](self, ask: Callable[[WriteTier], T]) -> Callable[[], T]:
        """`ask` put to the tier by a walk's worker: holding the run, for an action."""
        return self.asked_holding(THE_RUN_HELD, ask, acting_for=SOME_ACTION_ID)

    def asked_holding[T](self,
                         held: Fence | None,
                         ask: Callable[[WriteTier], T],
                         *,
                         acting_for: str | None = None) -> Callable[[], T]:
        """`ask` put to the tier over a session of its own, by a process holding `held` -
        no run, for `None` - and acting for `acting_for`, where it names an action.

        Closed on the way out, so a test leaves no session and no thread behind it.
        """
        def step() -> T:
            holding = Holding()

            with (
                write_mcp(self.endpoint,
                          answered_within=as_handed(WriteMcpWait)(
                          ).write_mcp_answered_within_seconds,
                          holding=holding,
                          receipts=create_autospec(Receipts, instance=True)) as tier,
                (holding.of(held, incident_id=_DONT_CARE_INCIDENT_ID) if held is not None
                 else nullcontext()),
                holding.acting_for(acting_for) if acting_for is not None else nullcontext()
            ):
                return ask(tier)

        return step


@contextmanager
def a_served_tier() -> Generator[AServedTier]:
    """The write tier over ports nobody has said the answers of, served on a port of its
    own for as long as the block runs."""
    flags = create_autospec(FlagProviderWrites, instance=True)
    platform = _a_platform()
    kept: list[Any] = []
    build_server(
        as_handed(WriteMcpEndpoint)(write_mcp_host=LOOPBACK, write_mcp_port=_DONT_CARE_PORT),
        flags,
        create_autospec(CodeHostWrites, instance=True),
        create_autospec(RepositoryOf, instance=True),
        platform,
        create_autospec(CacheStore, instance=True),
        _held_by_the_run_alone,
        told={}
    ).serve(run=lambda app, **_: kept.append(app))

    with served(kept[0]) as base_url:
        yield AServedTier(
            endpoint=as_handed(WriteMcpEndpoint)(write_mcp_host=LOOPBACK,
                                                 write_mcp_port=_the_port_in(base_url)),
            flags=flags,
            platform=platform
        )


def _a_platform() -> Mock:
    """The platform's port. Its four kinds of change are given to it one by one, each a
    stand-in for the member's own type: the port declares them and holds none, so one
    built from the port alone has no such member to ask."""
    platform: Mock = create_autospec(DeploymentPlatformWrites, instance=True)
    platform.rollbacks = create_autospec(ToldByTheAccount, instance=True)
    platform.scale_outs = create_autospec(ToldByItsMark, instance=True)
    platform.autoscaler_pins = create_autospec(ToldByItsMark, instance=True)
    platform.accelerator_pins = create_autospec(ToldByItsMark, instance=True)

    return platform


@contextmanager
def _held_by_the_run_alone(fence: Fence) -> Generator[bool]:
    yield fence == THE_RUN_HELD


def _the_port_in(base_url: str) -> int:
    return int(base_url.rsplit(":", maxsplit=1)[1])
