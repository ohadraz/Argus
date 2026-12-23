"""The collaborators this module's tests share, and the session its database is
named by - the database and its emptying being `postgres_testkit`'s.

The session is named here rather than in one directory, because the tests that
reach a database do not sit together: `component` holds most of them, and the
module's own suites may need one at any time.

Offered rather than imposed. Most of this module's tests are unit tests with no
database in sight, and an autouse fixture at this level would make every one of
them wait for a container to come up. A test that needs the database asks for
it, one at a time.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, create_autospec

import pytest
from incident_record import IsStillWanted
from orchestrator.walk import ports


@pytest.fixture
def record_outcome() -> MagicMock:
    """A stand-in for the port that writes down what an action did.

    A fixture rather than a builder, and here rather than in the files that
    ask for it, because pytest is what hands a fresh one to each test - which
    is the whole reason it is not simply called: a double shared between two
    tests carries the first one's calls into the second.
    """
    return cast(MagicMock, create_autospec(ports.RecordOutcome, instance=True))


@pytest.fixture
def transition_incident() -> MagicMock:
    """A stand-in for the port that moves an incident between statuses."""
    return cast(MagicMock, create_autospec(ports.TransitionIncident, instance=True))


@pytest.fixture
def still_wanted() -> MagicMock:
    wanted = cast(MagicMock, create_autospec(IsStillWanted, instance=True))
    wanted.return_value = True

    return wanted


@pytest.fixture
def attempts() -> MagicMock:
    """A stand-in for the Mitigator's attempts, which the mitigation node hands
    the action the gate admitted."""
    return cast(MagicMock, create_autospec(ports.MitigationAttempts, instance=True))


@pytest.fixture(scope="session")
def this_suites_session() -> str:
    """The nox session that gives this suite a compose project of its own, which
    `postgres_testkit` names where it refuses the e2e stack's."""
    return "test_module(module='orchestrator')"
