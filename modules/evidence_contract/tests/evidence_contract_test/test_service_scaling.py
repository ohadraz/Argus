"""What sizes a service, and whether it may be made any larger."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from evidence_contract import ServiceScaling

SOME_CEILING = 5


@pytest.mark.unit
@pytest.mark.parametrize(("wanted", "ceiling", "at_its_ceiling"), [
    pytest.param(SOME_CEILING - 1, SOME_CEILING, False, id="under it"),
    pytest.param(SOME_CEILING, SOME_CEILING, True, id="at it"),
    # Somebody sized it by hand, or lowered the ceiling, and the autoscaler has yet to act.
    pytest.param(SOME_CEILING + 1, SOME_CEILING, True, id="over it"),
    pytest.param(SOME_CEILING, None, False, id="nothing sizes it")
])
def test_a_service_is_at_its_ceiling_where_an_autoscaler_would_ask_for_no_more(
    wanted: int, ceiling: int | None, *, at_its_ceiling: bool
) -> None:
    Scenario() \
        .given(scaling := ServiceScaling(replicas_wanted=wanted, ceiling=ceiling)) \
        .when(lambda: scaling.is_at_its_ceiling) \
        .then(the_answer_was(at_its_ceiling))
