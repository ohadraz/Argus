"""Building the `LLMClient` a caller is handed, over the provider it was given.

The provider is the port next door (`ModelProvider`), and which vendor stands
behind it is chosen where processes are assembled (`apps`): this module wraps
whatever client a provider builds and names no vendor, no SDK and no setting.
That is what lets `from agent_runtime import LLMClient` cost a unit test nothing -
nothing here imports a vendor's SDK, so a caller that injects a double never loads
one.

Building, not selecting. Nothing here chooses between providers; the caller
already has.
"""

from __future__ import annotations

from core.replay import Replay

from agent_runtime.client import LLMClient, ModelProvider
from agent_runtime.model_policy import ModelPolicy
from agent_runtime.recorded_client import RecordedLLMClient
from agent_runtime.retried_client import RetriedLLMClient
from agent_runtime.traced_client import TracedLLMClient


def build_llm_client(provider: ModelProvider,
                     replay: Replay | None,
                     policy: ModelPolicy) -> LLMClient:
    """Builds the client an agent talks through, keeping a receipt when asked to.

    Built rather than fetched, and named so: each call asks the provider for a
    client of its own, and two callers that asked are holding two.

    Returned as the Protocol rather than as whatever the provider built, so
    that a caller holding one cannot reach past the interface into whatever
    answered.

    The wrapping happens here rather than at the call site because this is the
    one place that holds the policy and the client at once. `RecordedLLMClient`
    needs to be told which model it is recording and how much room that
    model's answers get, and neither is askable through the `LLMClient` it
    wraps - a Protocol with a policy on it would be a Protocol every caller
    could read one off. Both come off the policy this client was built with,
    so the receipt says what the call was given rather than what a decorator
    assumed.

    Without a `Replay` the client is not wrapped in a recorder rather than
    wrapped around one that discards: an agent that is not recording should not
    be paying for a decorator, and the absence should be visible in a stack
    trace.

    Traced always, by contrast, and inside the recorder. A span costs nothing
    until a process installs an SDK, so there is no absence worth making
    visible; and inside, so that what the span times is the call to the model
    and not the recorder's write. The span names the provider by the name the
    provider gives itself.

    And asked again, always, where an answer did not fit its schema
    (`RetriedLLMClient`): outside both, so that each of the two calls has a span
    and a receipt of its own.

    Positional after the provider, because `ClientFor` is: a caller holding a
    factory bound to its provider asks it for `(replay, policy)`. Both are
    required: `None` for a caller keeping no receipt says so, and a policy names
    the model, which nobody gets without choosing.
    """
    answering = TracedLLMClient(
        provider.client(policy),
        model=policy.model,
        provider=provider.name,
        room=policy.max_output_tokens
    )

    if replay is None:
        return RetriedLLMClient(answering)

    return RetriedLLMClient(RecordedLLMClient(
        answering, replay, target=policy.model, room=policy.max_output_tokens
    ))
