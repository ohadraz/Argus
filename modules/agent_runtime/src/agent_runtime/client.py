from __future__ import annotations

from typing import NamedTuple, Protocol

from core.replay import Replay

from agent_runtime.model_policy import ModelPolicy
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import Turn


class ModelDidNotAnswer(Exception):
    """Nothing usable came back from the model.

    The base of a split, because the ways differ in what a caller should do
    next. Catch this to mean "there is no answer"; catch a subclass to decide
    whether trying again could help.

    Named for the model rather than for any one shape of answer: what a turn
    was supposed to contain is the caller's business, and "the model declined"
    is the same event whatever was asked for.

    Here rather than with an adapter because these are the interface's, not a
    vendor's. What a caller does about a refusal is the same decision whoever
    answered, and a caller that had to import an adapter to name the failure
    it handles would know which vendor it was talking to.

    Carries what the attempt was billed, because not answering is not the same
    as being free. A refusal is a complete response and charged as one; a turn
    cut short generated to its cap before it was stopped, so its output is
    produced and billed in full. A caller that retried on either without
    charging for it would have a loop no bound could see - the one count that
    would notice is the one that never moves.

    Said as a `Turn` with nothing in it rather than as a second shape for
    spend. That is what happened - tokens went, nothing came back - and it
    means whoever is keeping a budget charges this the way it charges an
    answer, with one arithmetic rather than two to keep in agreement. The
    empty `tool_calls` is a fact too: an attempt that carried nothing asked
    for nothing, and a call count that moved would bound the wrong thing.

    Free by default, because most of these are raised by code with no usage to
    hand - a double, a test, an adapter that failed before the model answered.
    """

    def __init__(self, message: str, billed: Turn | None = None) -> None:
        super().__init__(message)
        self.billed = billed if billed is not None else Turn(
            text="", tool_calls=[], input_tokens=0, output_tokens=0
        )


class ModelRefused(ModelDidNotAnswer):
    """The model declined to answer.

    Not malformed - this is a complete, well-formed response that says no.
    Kept separate because it is the one outcome retrying cannot fix: the same
    evidence will be declined again. Escalate instead.

    `category` is the provider's word for why, where it gave one. For the log
    and the trace, which are read by whoever has to decide whether the request
    or the provider's policy is what needs looking at. It is the provider's
    vocabulary, so nothing in Argus decides on it and nobody is shown it.
    """

    def __init__(self,
                 message: str,
                 billed: Turn | None = None,
                 category: str | None = None) -> None:
        super().__init__(message, billed)
        self.category = category


class AnswerTruncated(ModelDidNotAnswer):
    """The model ran out of room before finishing - the room its answer was
    given, or its whole context window.

    Separate from the others because nothing is wrong with the model or the
    request - there was simply not enough room. It is the one failure here
    that more room would resolve, which is not the same as one a retry
    resolves: asking again through a seam that carries no larger bound puts
    the identical request, and differs from the first attempt only by
    resampling. A caller with no way to offer more room has nothing to buy.

    What to do about it is still the caller's call, not an adapter's - and
    the call costs something either way, which is why this carries what the
    attempt was billed. A turn stopped at its cap generated every token of
    that cap before it was stopped. Raised rather than returned so that
    deciding is not something a caller can forget to do.
    """


class TurnPaused(ModelDidNotAnswer):
    """The model paused mid-turn and expects to be resumed.

    Only reachable with server-side tools - ones the provider runs on its own
    infrastructure. Argus offers none, so this cannot happen; it is here
    precisely because it cannot. A pause that arrives anyway means an
    assumption about what was offered is wrong, and that should be loud rather
    than quietly mistaken for a turn that finished.
    """


class Misfit(NamedTuple):
    """An answer that did not fit, as the model wrote it, and each place in it
    that did not."""

    written: Turn
    places: list[str]


class AnswerMalformed(ModelDidNotAnswer):
    """What the model wrote does not fit the schema it was asked in.

    Said by the provider, where it checked, or by the client around it
    (`FittedLLMClient`), and never by a caller that read the answer: what came
    back may be cut short or empty, and a tool call in it was never made. The one
    failure here that asking again can cure, which `RetriedLLMClient` does once
    for every caller - so one reaching a caller is the second, or a first that
    left no time for another.

    `misfit` is the answer and what did not fit in it, for whoever asks again to
    say. None where the provider refused the answer: it hands over no turn, so
    there is none to send back.
    """

    def __init__(self,
                 message: str,
                 billed: Turn | None = None,
                 misfit: Misfit | None = None) -> None:
        super().__init__(message, billed)
        self.misfit = misfit


class EndingUnknown(ModelDidNotAnswer):
    """The model's turn ended in a way Argus has no name for.

    A provider may add a way to end a turn at any time. Read as an ordinary
    ending, whatever it means goes unnoticed, and what came with it is taken for
    an answer - a call half written, or none at all. So a turn is finished only
    where its ending is one Argus knows for a finished one, and this is every
    other: a word for the adapter to learn.
    """


class ModelUnavailable(Exception):
    """The model could not be reached for now - too many requests, overloaded,
    a server error, or a connection that failed or timed out - after whatever
    retrying the implementation does itself.

    Not a `ModelDidNotAnswer`: nothing was asked of the model, nothing was
    billed, and a caller that treats a refusal as final would be wrong to
    treat this so. Its own type so that a caller able to go on without the
    answer can say so without naming a vendor's errors - and only these: a
    request rejected as asked is not the model being unavailable, and is
    `RequestRejected`.
    """


class RequestRejected(Exception):
    """The model's API rejected the request as asked - a request it would not
    take, or an account it would not serve - said in the API's own words.

    Not `ModelUnavailable`: asking again gets the same answer, so a caller
    told it was for now would ask again. And not a `ModelRefused`, which is the
    model reading the request and declining to answer it; nothing here reached
    the model. Its own type because the vendor's says the failure in its own
    display form, a status and the whole response body, and that form is what
    reached the walk, Slack and the postmortem wherever a step said why it
    stopped. Loud all the same: in a replay it is a recording that no longer
    matches.
    """


class OutOfTime(Exception):
    """The agent's time ran out while the model was being asked: an attempt
    was still running at the deadline, a retry could not be waited for inside
    it, or none was left to ask with.

    Not `ModelUnavailable`: the model was not unavailable, and a caller told it
    was puts the whole run back to be tried minutes later, when what happened
    is the agent's own bound. Nor a `ModelDidNotAnswer`: nothing came back that
    Argus can read a bill from. Its own type so the loop can end the agent as
    running out of time ends it, naming the time whether or not its budget has
    reached the bound yet.
    """


class LLMClient(Protocol):
    """What Argus needs from a reasoning model, stated in Argus's own terms.

    One way of asking. `converse(transcript, tools) -> Turn` hands the model a
    conversation and a set of tools, and gets back whatever it wants to do next -
    which is usually not an answer but a request for evidence. Argus never poses
    a question whose evidence it has already chosen: deciding *what to look at*
    is the investigation, and it cannot be expressed as a single question.

    Not `complete(prompt) -> str`. A string-in/string-out seam would push prompt
    wording and response parsing into every caller, and would let a test double
    satisfy the type while saying nothing about whether the real adapter works.
    The shape here can only be implemented by something that actually takes a
    turn.

    Nothing crossing this boundary is a vendor's shape, `Transcript` included.
    A tool result is matched to the request it answers by an id the API issued,
    which makes the record of an exchange look wire-shaped - but looking like
    the wire is not being the wire, and a Protocol that named the SDK's types
    would put Anthropic in every caller that holds a conversation. The adapter
    renders a `Transcript` into messages; nobody above it knows what one is.

    A tool call's arguments are of the shape its tool was offered with: every
    key the schema requires is there, and every value is of its type, at every
    depth. A text that held one was read as it. The client `build_llm_client`
    builds holds any provider to it, and raises `AnswerMalformed` where an answer
    does not fit. What the values mean
    is the caller's to read, and so is a call to a tool it never offered.

    How much room the answer gets is no caller's to say: it is the policy's the
    client was built with (`ModelPolicy.max_output_tokens`), one figure for every
    call an agent makes.

    `within` is how many seconds the call may take, retries and all, and `None`
    is no bound beyond the implementation's own. Past it the call raises
    `OutOfTime`; given none at all (`within <= 0`), it asks nothing. The figure
    is what the agent has left of its own bound, on a monotonic clock.
    """

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = ...) -> Turn: ...


class ModelProvider(Protocol):
    """Whoever answers Argus's model calls, as the composition root hands it out.

    The port the rest of `agent_runtime` is built against, named for the role: the
    factory that wraps a client in a trace and a receipt asks this for the
    client and never learns which vendor stands behind it. Which one is chosen
    where processes are assembled (`apps`), and that choice is the only place a
    vendor is named.

    `client` is one client for one policy, built when asked. The policy is
    which model answers and how hard it is asked to think, and the provider is
    what knows how its own vendor spells either.

    `name` is the provider as telemetry names it (`gen_ai.provider.name`), a
    property rather than an attribute so that a frozen value can answer it.

    There is no default policy. A model is a name in one provider's catalogue,
    and a policy every caller got without naming one is a model every caller got
    without choosing it - so whoever assembles an agent names its model.
    """

    @property
    def name(self) -> str: ...

    def client(self, policy: ModelPolicy, /) -> LLMClient: ...


class Conversation(Protocol):
    """The one call a loop that talks to a model makes.

    Narrower than `LLMClient` on purpose. A loop asks for a turn and reads what
    the model wants next; it has no business holding a client, choosing a token
    bound, or knowing that either exists. What it is handed is this, and every
    unit test of a loop hands it a script.

    A `Protocol` rather than a `Callable` alias, because a test has to build a
    double from it and an alias is not introspectable at runtime -
    `create_autospec` needs a real class or function to read a signature off.
    The alternative was a module-level function existing to be that name, whose
    body nothing ever called.

    `within` is how many seconds the turn may take, as `LLMClient.converse`
    takes it.
    """

    def __call__(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition], /,
                 *,
                 within: float | None = None) -> Turn: ...


# Here, beside the interface it produces, rather than in `conversing`, the one
# module that takes it, or `building.py`, whose function answers it: a type
# belongs with what it produces rather than with one function that produces or
# takes one.
class ClientFor(Protocol):
    """How a caller that records its calls gets a client for one incident.

    A factory rather than a client, because the receipt belongs to an incident
    while the client does not: a wrapper holding one incident, shared across a
    process, would file every later incident's calls under the first one.

    `policy` is which model is to answer and how hard it is asked to think,
    and it is required: a model is named by whoever assembled the agent - the
    same place that already decides which payment provider answers the revenue
    question - and a default here would be a model every caller got without
    choosing one.

    A `Protocol` rather than a `Callable` alias, so that the arguments keep
    their names where a stand-in is written against it.
    """

    def __call__(self, replay: Replay, policy: ModelPolicy) -> LLMClient: ...
