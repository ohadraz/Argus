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
from agent_runtime.fitted_client import FittedLLMClient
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
    one place that holds the policy and the client at once. A receipt and a span
    say which model was asked, how hard it was asked to think, under which brief
    and with how much room, and none of it is askable through the `LLMClient`
    they wrap - a Protocol with a policy on it would be a Protocol every caller
    could read one off. So both are handed the policy this client was built
    with, and say what the call was given rather than what a decorator assumed.

    Without a `Replay` the client is not wrapped in a recorder rather than
    wrapped around one that discards: an agent that is not recording should not
    be paying for a decorator, and the absence should be visible in a stack
    trace.

    Traced always, by contrast, and inside the recorder. A span costs nothing
    until a process installs an SDK, so there is no absence worth making
    visible; and inside, so that what the span times is the call to the model
    and not the recorder's write. The span names the provider by the name the
    provider gives itself.

    And held to its tools' schemas, always, whichever provider answered
    (`FittedLLMClient`), then sent back once where it did not fit
    (`RetriedLLMClient`): both outside the receipt and the span, so that each of
    the two calls has its own of each, holding what the model wrote.

    Positional after the provider, because `ClientFor` is: a caller holding a
    factory bound to its provider asks it for `(replay, policy)`. Both are
    required: `None` for a caller keeping no receipt says so, and a policy names
    the model, which nobody gets without choosing.
    """
    answering = TracedLLMClient(provider.client(policy), policy, provider=provider.name)

    if replay is None:
        return RetriedLLMClient(FittedLLMClient(answering))

    return RetriedLLMClient(FittedLLMClient(RecordedLLMClient(answering, replay, policy)))
