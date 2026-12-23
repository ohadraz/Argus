"""The collaborators an attempt is built with, as this module's tests share them.

Fixtures rather than builders, because pytest is what hands a fresh one to each
test - which is the whole reason they are not simply called: a double shared
between two tests carries the first one's calls into the second.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, create_autospec

import pytest
from core.still_wanted import wanted_throughout
from mitigation import AttemptLedger, Resuming, ports
from mitigation_contract import Claimed

from mitigation_test.framework.attempts import (
    THE_ACTION_THIS_ATTEMPT_CLAIMED,
    Acting,
    an_estate_nobody_checks,
)


@pytest.fixture
def ledger() -> MagicMock:
    """Where an attempt writes its rows: a claim this attempt wins, and no line
    announcing its action on file - unless a case says otherwise."""
    rows = cast(MagicMock, create_autospec(AttemptLedger, instance=True))
    rows.claim.return_value = Claimed(action_id=THE_ACTION_THIS_ATTEMPT_CLAIMED)
    rows.action_announced.return_value = False

    return rows


@pytest.fixture
def record_outcome() -> MagicMock:
    """A stand-in for the port that writes down what an action did to its
    candidate."""
    return cast(MagicMock, create_autospec(ports.RecordOutcome, instance=True))


@pytest.fixture
def take() -> MagicMock:
    return cast(MagicMock, create_autospec(ports.TakeAction, instance=True))


@pytest.fixture
def acting_for() -> Acting:
    return Acting()


@pytest.fixture
def still_wanted() -> MagicMock:
    """The walk's question, bound to its incident: wanted, until a case says a
    person ended it."""
    wanted = cast(MagicMock, create_autospec(wanted_throughout))
    wanted.return_value = True

    return wanted


@pytest.fixture
def estate() -> Resuming:
    """What a resumed attempt reads and carries on with, each answering as a
    claim that nothing landed and a change still Argus's would - until a case
    says otherwise."""
    return an_estate_nobody_checks()
