"""The provider, built into a client by the kernel's factory, as an agent holds it -
recorded, as production runs it, with only the vendor's SDK client doubled.

Here because nothing else assembles the whole path. The recorder implements the
same Protocol as the thing it wraps, and a default declared on one
implementation and not the other is invisible from both ends: the agent above
still calls two arguments, the adapter below still reads a figure and believes
it, and every suite passes while the per-agent cap is discarded one layer down.
That is not a hypothetical - it is what happened, and it was the factory's own
wiring that nothing drove.
"""

from __future__ import annotations

from typing import Final

import pytest
from agent_runtime import Ask, build_llm_client
from argus_testkit import Kept, Scenario
from core.models import ModelPolicy
from core.replay import Replay, ReplayEntry
from llm_anthropic import AnthropicProvider

from llm_anthropic_test.framework.assertions import the_vendor_was_asked_for
from llm_anthropic_test.framework.builders import a_tool_on_offer
from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

# What a turn is asked, where it is not the subject.
DONT_CARE_ASKED: Final = "dont care what was asked"
DONT_CARE_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
# Whichever model a client is built under, where the case is about something else.
DONT_CARE_MODEL = "dont-care-model"

# What Code-Fix is configured to get, stated rather than read: the subject here
# is whether a policy survives the wiring, not what today's deployment sets.
# Above `LARGEST_UNSTREAMED_ANSWER` by design - an answer that is a whole file
# can only be asked for by streaming, so the figure and the transport are one
# fact and a test that checked either alone would pass on half a defect.
A_WHOLE_FILES_WORTH_OF_ROOM = 128_000


@pytest.mark.component
def test_a_recorded_agent_asks_the_vendor_for_the_room_its_policy_gave_it() -> None:
    # Driven through the whole assembly - factory, recorder, adapter, SDK -
    # because the defect this exists for lived in none of them and in the
    # joins. The recorder declared a cap of its own and handed it down; the
    # adapter reads any figure it is given as the caller's word; and the seam
    # an agent holds calls with two arguments, so the recorder's figure was
    # the one supplied every time. A per-agent cap read from configuration was
    # therefore discarded one layer below where it was set, on every
    # production conversation there has ever been, and the streaming path was
    # unreachable.
    #
    # Recorded rather than bare, because that is the only shape production
    # runs in: an unrecorded client would traverse the one path where the
    # defect could not occur.
    an_api = an_api_that_answers()
    a_code_fix_policy = ModelPolicy(model=DONT_CARE_MODEL,
                                    max_output_tokens=A_WHOLE_FILES_WORTH_OF_ROOM)
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            writing_whole_files := build_llm_client(
                AnthropicProvider(settings_that_reach_no_api(), sdk=an_api),
                Replay(DONT_CARE_INCIDENT_ID, Kept[ReplayEntry]().take),
                a_code_fix_policy
            )
        ) \
        .when(
            # Two arguments, as the loop above one of these has: the room is
            # nobody's to name up there, which is what made a default declared
            # here the last word on it.
            lambda: writing_whole_files.converse(dont_care_transcript, [a_tool_on_offer()])
        ) \
        .then(
            the_vendor_was_asked_for(an_api, A_WHOLE_FILES_WORTH_OF_ROOM)
        )
