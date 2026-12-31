"""The chat platform as each process is given it.

What is posted there, where and how, is `communication`'s, and tested there. That the
webhook process believes what is signed with its secret is asked of its whole
application, in `tests/integration/test_the_addresses_configured_outside.py`.
"""

from __future__ import annotations

import pytest
from apps.adapters.chat import ChatSettings, the_chat_platform_read
from argus_testkit import Scenario, as_handed, the_answer_was


@pytest.mark.unit
def test_a_deployment_with_no_token_has_no_platform_to_ask() -> None:
    a_deployment_without_one = as_handed(ChatSettings)(slack_bot_token="")

    Scenario() \
        .when(lambda: the_chat_platform_read(a_deployment_without_one)) \
        .then(the_answer_was(None))
