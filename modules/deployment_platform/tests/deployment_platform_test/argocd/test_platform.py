"""Both deployment-platform ports over one Argo CD server, as the write tier holds
them.

What each intent and each read makes of the server is pinned in the suites of the
parts this is assembled from. Here is what is the assembly's own: the one client
under all of them, let go of when the platform is.
"""

from __future__ import annotations

from unittest.mock import Mock

import httpx2
import pytest
from argus_testkit import Scenario, as_handed, attempting
from deployment_platform import DeployedServiceSettings
from deployment_platform.argocd import ArgoCd

from deployment_platform_test.framework.argocd_in_process import argo_cd_settings

DONT_CARE_SERVICE = "kuki-service"
DONT_CARE_ACCOUNT = "shuki"


@pytest.mark.integration
def test_a_platform_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    server = Mock(return_value=httpx2.Response(404))
    argo_cd = ArgoCd(argo_cd_settings(DONT_CARE_ACCOUNT),
                     as_handed(DeployedServiceSettings)(deployed_services=()).of,
                     transport=httpx2.MockTransport(server))
    argo_cd.close()

    Scenario() \
        .given(argo_cd) \
        .when(attempting(lambda: argo_cd.deployments_of(DONT_CARE_SERVICE))) \
        .then(lambda _: _nothing_was_asked(server))


def _nothing_was_asked(server: Mock) -> bool:
    if server.called:
        raise AssertionError(
            f"Expected Argo CD asked nothing, and it was asked [{server.call_args}]."
        )

    return True
