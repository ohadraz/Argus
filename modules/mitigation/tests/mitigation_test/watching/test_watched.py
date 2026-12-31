from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core import new_id
from mitigation import Action, IncidentWaitedOn
from mitigation.watching import Watched

from mitigation_test.framework.builders import (
    ACTION_TIME,
    DONT_CARE_FLAG,
    an_action_restarting,
    an_action_setting,
    wanted_all_along,
)

_THE_SERVICE_PAGED = "some-service"
_A_DEPENDENCY_OF_IT = "some-dependency-of-it"


@pytest.mark.unit
@pytest.mark.parametrize(("action", "a_dependency"), [
    pytest.param(an_action_restarting(_THE_SERVICE_PAGED), False, id="the service paged"),
    pytest.param(an_action_restarting(_A_DEPENDENCY_OF_IT), True, id="a dependency"),
    pytest.param(an_action_setting(DONT_CARE_FLAG, enabled=False, service=_A_DEPENDENCY_OF_IT),
                 False, id="a flag of a dependency, which starts no process")
])
def test_the_watch_is_told_a_restart_was_of_a_dependency(
    action: Action, *, a_dependency: bool
) -> None:
    # It reads the paged service's minutes, and asks its process only about a restart of
    # its own.
    Scenario() \
        .given(
            watched := Watched(action=action, acted_from=ACTION_TIME,
                               waiting_on=_an_incident_on(_THE_SERVICE_PAGED))
        ) \
        .when(lambda: watched.a_dependency_was_restarted) \
        .then(the_answer_was(a_dependency))


def _an_incident_on(service: str) -> IncidentWaitedOn:
    return IncidentWaitedOn(incident_id=new_id(), service=service,
                            still_wanted=wanted_all_along(), onset=None,
                            incident_began=None, rule=None)
