"""The translation between a conversation Argus is holding and the messages
Anthropic's API expects, both ways.

`to_messages` renders a `Transcript` as the messages a request carries,
`to_tool` a `ToolDefinition` as the offer the API reads, and `to_turn` an
answer as the `Turn` a loop works in - repairing on the way the two slips this
vendor's model makes in a call's arguments. Functions over Argus's types and
the SDK's, with no client behind them: `adapter` is what asks, and calls them,
and their rules are tested against hand-built values without a client, a key or
a recording.

Anthropic's words for a message, its blocks and a tool offer are declared
here, once each - a few, such as a message's own `type`, for the suites and
scripts that spell them rather than for these functions; those a suite or a
script spells are exported from the package beside the provider.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any, Final, cast

from agent_runtime import (
    Ask,
    Notice,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
    Verbatim,
    with_escapes_resolved,
)
from anthropic.types import (
    CacheControlEphemeralParam,
    ContentBlockParam,
    Message,
    MessageParam,
    TextBlockParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlockParam,
    Usage,
)

# Anthropic's own vocabulary for the parts of a message. Named here because
# this is the module that reads and writes them - a loop above holds a
# `Transcript` and a `Turn`, and never learns that a tool result is a content
# block.
#
# Public, unlike most of what this module knows, so that nothing has to restate
# them: one declaration of each is one fact about a third party, where a second
# copy is a second opinion that drifts the first time one is corrected. That is
# not an invitation to read them further up - a module comparing a block's
# `type` has been handed the wire when it should have been handed the domain.
#
# Named for the field rather than the spelling. `TOOL_USE_TYPE` and
# `TOOL_USE_STOP_REASON` (`adapter`'s, with the other stop reasons) are the same
# string and different things, and one name for both would claim the API
# promised they move together.
#
# `Final` is load-bearing: the SDK types these fields as `Literal`s, so a bare
# `str` fails on the way in and stops mypy narrowing the content union on the
# way out - compared against a plain variable every block stays every kind.
USER_ROLE: Final = "user"
ASSISTANT_ROLE: Final = "assistant"
SYSTEM_ROLE: Final = "system"

TEXT_TYPE: Final = "text"
TOOL_RESULT_TYPE: Final = "tool_result"
TOOL_USE_TYPE: Final = "tool_use"
THINKING_TYPE: Final = "thinking"
REDACTED_THINKING_TYPE: Final = "redacted_thinking"
MESSAGE_TYPE: Final = "message"

# What separates two text blocks of one turn when they are joined. A newline
# rather than a space: the blocks are paragraphs of one account, and running
# them together would misrepresent where the model paused.
_BETWEEN_WHAT_IT_SAID: Final = "\n"


class NoticeChannel(StrEnum):
    """Where Argus's notice to the model (`Notice`) goes on the wire.

    Outside every tool result, because a result is where text from outside
    Argus arrives, and the notice is Argus's own word: as a system message
    mid-conversation - the operator's channel - on a model that takes one
    (`TAKE_A_SYSTEM_MESSAGE`), and as text after the results, in the same
    message, on every other. Which one is read off the model
    (`a_notice_channel_for`), never chosen by a caller.

    The investigator eval ran both against the last result on Sonnet 5.5
    (2026-12-05, commit d21fcc76, `tests/eval/results/investigator.tsv`, three
    cases at ten samples a channel): every channel held ten of ten on every
    case. So neither lost a bar the last result held, and the run cannot rank
    them; the rule set before it ran - on a model taking a system message, the
    first of the two that holds every bar - chose the system message. Text
    after the results stands for every other model on Sonnet 5.5's evidence
    alone."""

    AS_THE_SYSTEM = "as_the_system"
    AFTER_THE_RESULTS = "after_the_results"


# The models that take a system message mid-conversation: Anthropic's reference
# list, cut to the models `CONTEXT_WINDOWS` (`adapter`'s) holds, with Sonnet 5
# left out where the vendor's sources disagree on it. It decides where every
# notice goes (`a_notice_channel_for`): a model outside it is not known to take
# a system message, so it is sent the notice as text after the results instead.
TAKE_A_SYSTEM_MESSAGE: Final = frozenset({
    "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5",
    "claude-opus-5-5", "claude-opus-5", "claude-opus-4-8",
    "claude-sonnet-5-5",
    "claude-haiku-5-5"
})


def a_notice_channel_for(model: str) -> NoticeChannel:
    """Where a notice to `model` goes: as a system message on a model that
    takes one, and as text after the results on every other."""
    if model in TAKE_A_SYSTEM_MESSAGE:
        return NoticeChannel.AS_THE_SYSTEM

    return NoticeChannel.AFTER_THE_RESULTS


# Anthropic's own vocabulary for a tool offer, named here because this is the
# one module that writes it. Every caller holds a `ToolDefinition` and never
# assembles a schema by hand - which is the point: the strictness rules
# below are easy to half-apply, and a schema that half-applies them is quietly
# permissive rather than broken.
# `NAME_KEY` is a tool's name wherever Anthropic writes one: in the offer, and
# in a `tool_use` block that calls it.
NAME_KEY: Final = "name"
DESCRIPTION_KEY: Final = "description"
INPUT_SCHEMA_KEY: Final = "input_schema"
STRICT_KEY: Final = "strict"

# And JSON Schema's, for the part of the offer that stamps it strict.
TYPE_KEY: Final = "type"
PROPERTIES_KEY: Final = "properties"
REQUIRED_KEY: Final = "required"
ADDITIONAL_PROPERTIES_KEY: Final = "additionalProperties"
OBJECT_TYPE: Final = "object"
ARRAY_TYPE: Final = "array"
STRING_TYPE: Final = "string"

# Anthropic's words for a message and the blocks in it, which this module
# writes by key rather than by keyword. `TYPE_FIELD` is the `type` every block,
# message and error names itself by - not JSON Schema's, which is `TYPE_KEY`.
ROLE_KEY: Final = "role"
CONTENT_KEY: Final = "content"
TYPE_FIELD: Final = "type"
ID_KEY: Final = "id"
INPUT_KEY: Final = "input"
TOOL_USE_ID_KEY: Final = "tool_use_id"
IS_ERROR_KEY: Final = "is_error"
TEXT_KEY: Final = "text"

# How a model writes a tool argument when it slips out of JSON into its own
# call syntax, inside another argument's string: the prose ends with the
# closing tag of the argument it was in, and the value that should have been
# an argument of its own follows the opening tag of that one. Both halves are
# quoted from real submissions rather than guessed.
_A_PARAMETER_OPENS: Final = '<parameter name="'
_ITS_NAME_ENDS: Final = '">'

# What comes right before such an opening tag when the model has slipped: the
# closing tag of whatever it was writing - its own argument's, or an earlier
# parameter's it wrote the same way. A tag opened in the middle of a sentence is
# something the prose says, not a call.
_A_CLOSING_TAG_ENDS_IT: Final = re.compile(r"</[A-Za-z_][\w-]*>\s*$")

# The two JSON Schema types a model writes as JSON inside a tag, and what each
# decodes to. A string argument written in a tag is not JSON at all, so there is
# nothing to tell where it ends.
_DECODED_AS: Final[Mapping[str, type]] = {ARRAY_TYPE: list, OBJECT_TYPE: dict}

logger = logging.getLogger(__name__)

# What a turn offers the API to keep, so the next turn does not pay for it
# again. Five minutes, which is the shorter of the two lifetimes and the right
# one here: an investigation's turns follow each other in seconds, and each
# read restarts the clock, so the entry stays warm for as long as the loop is
# running and the longer lifetime would only double the write premium.
#
# Public and shared with the tests that assert on it, like the vocabulary
# above: "ephemeral" is Anthropic's word, and a second spelling of it in a test
# would be a second opinion about a third party rather than a check on this one.
EPHEMERAL_CACHE: Final = CacheControlEphemeralParam(type="ephemeral")

# What a turn that reasoned and then said and asked for nothing goes back as.
# Its reasoning is never resent, so without this it would be a message with no
# content, and the API refuses one of those as it refuses a text block with no
# text.
_A_TURN_THAT_SAID_NOTHING: Final = "(This turn said nothing.)"

# The blocks that hold a turn's reasoning, sent back only beside the history
# they were made in.
_THOUGHTS: Final = frozenset({THINKING_TYPE, REDACTED_THINKING_TYPE})

# Where a response under the beta that lets a request drop a thought
# (`adapter`'s `THINKING_BINDING_BETA`) lists what the API did to the request,
# and the entry it writes for a thought it dropped.
INPUT_TRANSFORMATIONS_KEY: Final = "input_transformations"
THINKING_DROPPED_TYPE: Final = "thinking_dropped"


def to_messages(transcript: Transcript,
                *,
                notice_as: NoticeChannel = NoticeChannel.AFTER_THE_RESULTS,
                echo_under: str | None = None
                ) -> list[MessageParam]:
    """Renders a conversation Argus is holding as the messages the API expects.

    The whole of what this module knows about transcripts, and the reason
    `Transcript` can stay Argus's own type: a loop appends `Ask`, `Turn`,
    `ToolResults` and `Notice` and never learns that a tool result is a content
    block with an `is_error` flag.

    A `Notice` goes where `notice_as` says - the client reads it off the
    model (`a_notice_channel_for`), and text after the results, which every
    model takes, where nobody says - after the message before it, wherever it
    stands in the transcript, so a conversation resent whole is the same
    request up to its last turn, and its cached prefix holds. It must follow
    what the model is told and come before the model's turn or the end, on
    either channel: the API takes a system message nowhere else, and one
    transcript is not sent on one channel and refused on the other.

    A `Turn`'s `reasoning` is not rendered here, deliberately; `to_turn` records
    why, since that is where it was read out of the response. Given
    `echo_under` - what this request's system prompt and tools are, as the
    client names them - a turn that kept its blocks goes back as the model sent
    it instead (`_as_the_model_sent_it`), its thoughts with it where they are
    still valid.

    Public rather than private because it is a pure function with real rules in
    it - which side each entry is attributed to, and that one turn's results
    travel together - and those rules are worth testing without a client, a key
    or a recording.
    """
    _each_notice_between_what_the_model_is_told_and_its_turn(transcript)
    messages: list[MessageParam] = []

    for exchange in transcript:
        if isinstance(exchange, Notice):
            _say_the_notice(messages, exchange.text, notice_as)
        else:
            messages.append(_a_message_sent_for(exchange, echo_under))

    return messages


def _a_message_sent_for(exchange: Ask | Turn | ToolResults, echo_under: str | None) -> MessageParam:
    """One entry as the message it becomes: a turn that kept its blocks, as
    the model sent it, where its thinking is sent back; everything else as
    Argus reads it."""
    if isinstance(exchange, Turn) and echo_under is not None and exchange.verbatim is not None:
        return _as_the_model_sent_it(exchange.verbatim, echo_under)

    return _a_message_for(exchange)


def _each_notice_between_what_the_model_is_told_and_its_turn(transcript: Transcript) -> None:
    """Refuses a transcript with a notice anywhere but after what the model is
    told - results or a remark - and before the model's own turn or the end.

    On Argus's own types, before anything is rendered, so the rule is one for
    both channels: a system message must follow a user message and be followed
    by an assistant turn or nothing, and text after the results written into
    the model's own turn would send Argus's words back as the model's."""
    for at, exchange in enumerate(transcript):
        if not isinstance(exchange, Notice):
            continue

        before = transcript[at - 1] if at > 0 else None
        after = transcript[at + 1] if at + 1 < len(transcript) else None

        if not isinstance(before, Ask | ToolResults):
            raise ValueError("a notice follows what the model is told, never the model's own "
                             "turn or nothing at all")

        if after is not None and not isinstance(after, Turn):
            raise ValueError("a notice is followed by the model's turn or by nothing, never by "
                             "what the model is told or another notice")


def _as_the_model_sent_it(kept: Verbatim, bound_to: str) -> MessageParam:
    """A turn sent back as its own blocks, for a request bound to `bound_to`.

    Its thoughts go only where it was made beside the same system prompt and
    tools. Argus adds a tool once, mid-conversation, so the turns made before
    are a leading run, and leaving their thoughts out - every other block of
    them as sent - keeps every later thought valid, where sending them would
    have each request drop the first and every one after it.

    A turn left with nothing but thoughts is followed by the words a turn that
    said nothing is sent as: a thought's history ends before its own message,
    so words after it leave it valid, and written the same way on every request
    they leave every later history unchanged too.
    """
    blocks = [block for block in kept.blocks
              if kept.bound_to == bound_to or block[TYPE_FIELD] not in _THOUGHTS]

    if all(block[TYPE_FIELD] in _THOUGHTS for block in blocks):
        blocks.append({TYPE_FIELD: TEXT_TYPE, TEXT_KEY: _A_TURN_THAT_SAID_NOTHING})

    # The blocks as the API wrote them, which are what it reads back: typed as
    # its content blocks here, where they go back to it unchanged.
    return {ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: cast(list[ContentBlockParam], blocks)}


def _say_the_notice(messages: list[MessageParam], notice: str, channel: NoticeChannel) -> None:
    """`notice` put after the last of `messages`, as `channel` says: a system
    message of its own, or a text block after what the last message holds."""
    if channel is NoticeChannel.AS_THE_SYSTEM:
        messages.append(MessageParam(role=SYSTEM_ROLE, content=notice))
        return

    last = messages[-1]
    content = last[CONTENT_KEY]
    blocks = ([TextBlockParam(type=TEXT_TYPE, text=content)] if isinstance(content, str)
              else list(content))
    last[CONTENT_KEY] = [*blocks, TextBlockParam(type=TEXT_TYPE, text=notice)]


def to_tool(tool: ToolDefinition) -> ToolParam:
    """Renders one tool as the API expects a tool offer to look.

    Always strict, and not by a per-tool choice. The dispatcher looks a
    tool up by name and calls it with whatever arrived; an argument the
    schema never promised is one nothing is written to handle. Strict mode
    is what makes the arguments a dispatcher receives exactly the arguments
    it declared - and `additionalProperties: false` is the half of that
    which is easiest to leave out, which is why it is written here rather
    than asked of every caller.

    Strict at every depth, not only at the top. A tool taking a list of
    records - a patch of whole files, each a path and its contents -
    carries objects the caller wrote, and the API demands the same of those.
    It refuses the whole request over one of them, so a nested object left
    permissive takes every other tool in the call down with it.

    Public for the reason `to_messages` is, and for one more: an eval's pool
    is named by the offer exactly as the model sees it, and this is the only
    rendering that carries every field the model reads.
    """
    return cast(ToolParam, {
        NAME_KEY: tool.name,
        DESCRIPTION_KEY: tool.description,
        STRICT_KEY: True,
        INPUT_SCHEMA_KEY: _strictly(
            {
                TYPE_KEY: OBJECT_TYPE,
                PROPERTIES_KEY: tool.properties,
                REQUIRED_KEY: tool.required
            }
        )
    })


def _strictly(schema: Any) -> Any:
    """The same schema, with every object in it forbidding what it did not name.

    A copy rather than an edit in place: `properties` is the caller's own
    fragment, usually a module-level constant, and stamping it where it lies
    would rewrite the definition somebody wrote rather than the offer being
    sent.

    Set rather than defaulted, so a fragment that said `true` is corrected
    rather than honoured. There is no tool here for which permissive is the
    right answer, and one arriving that way is a mistake rather than a choice.
    """
    if isinstance(schema, dict):
        stamped = {key: _strictly(value) for key, value in schema.items()}

        if stamped.get(TYPE_KEY) == OBJECT_TYPE:
            stamped[ADDITIONAL_PROPERTIES_KEY] = False

        return stamped

    if isinstance(schema, list):
        return [_strictly(item) for item in schema]

    return schema


def to_turn(message: Message,
            offered: Sequence[ToolDefinition] = (),
            bound_to: str | None = None) -> Turn:
    """Reads one API response into the shape the loop works in.

    The other direction of `to_messages`, and here for the same reason: turning
    a vendor's payload into Argus's shape is this module's whole job. `Turn`
    itself knows nothing about it, so a module holding one does not depend on
    whoever answered.

    Every half selects by block type rather than by position. A response from
    a thinking model opens with a thinking block, so the first block is the
    model's reasoning far more often than it is the model's answer - and
    reasoning is not narration. It is the model working, frequently revising
    itself, and publishing it as Argus's account of an incident would put
    discarded conclusions in front of a human as though they were held ones.

    Which is why it is carried in a field of its own rather than dropped or
    joined to the text. Why a wrong hypothesis looked right is the most
    useful thing a later reader of an incident can have, and this response is
    the only place it ever exists; what is not read out of it here is gone.
    Nothing that narrates goes near it.

    It is not sent back either, unless a client is told to send it (`bound_to`,
    below), and that is a decision rather than a rule. Anthropic's guidance is
    to send thinking blocks back unchanged while a conversation continues on
    the same model, and `SUMMARISED_THINKING` (`adapter`'s) means the blocks
    hold real reasoning text rather than empty shells - so something is
    genuinely being dropped. Against that, measured: on Sonnet 5 they were not
    load-bearing. On Sonnet 5.5 the eval decided nothing (2026-12-05, commit
    d21fcc76, three cases at five runs an arm - below the ten a batch needs -
    over walks of two or three turns, every case at five of five or none on
    both arms; `tests/eval/results/investigator.tsv`), so the default stands by
    the rule in spec §17, and whether long walks gain from it is open. Sent
    back, each turn's reasoning joins the cached prefix: written to the cache
    once and read on every later turn at the cache's price - but the run's
    token bound charges every token read, cached or not, so it is reached
    sooner, and an arm that loses may only have been cut off.

    Given `bound_to` - what the request's system prompt and tools were, as the
    client names them - the turn also keeps its blocks as they arrived
    (`Verbatim`), to be sent back as the model sent them rather than as it is
    read here: each block is valid only beside the history it was made in,
    byte for byte, and Argus's reading of a turn is not that history. Without
    it nothing is kept, and the turn is what it always was.

    Text is joined rather than taken first, because one turn's words arrive as
    however many blocks the API chose to break them into and they are one
    account. Only a real `tool_use` block becomes a call: a model that wrote a
    call into its visible text - which happens when thinking is off - asked for
    nothing, and dispatching it would run something nobody requested.

    A call's arguments are read as the model meant them, which is two repairs
    of its own habits rather than of the API's: an argument it wrote in its
    native call syntax inside another one (`_with_parameters_recovered`), and a
    character it escaped instead of writing (`_arguments_as_written`). Both are
    this vendor's model's, so both are made here, where every agent's answer
    passes once. Both need the tools the request `offered`: an argument is
    given back only under a name the tool declares and in the type it declares,
    and a character is written out only in an argument it declares prose. With
    none offered, neither is made. In that order, so a file recovered out of
    prose arrives as the model wrote it rather than repaired as the prose it
    was written inside.

    Public for the same reason as `to_messages`: the rules above are worth
    testing against a hand-built response, without a client, a key or a
    recording.
    """
    declared = {tool.name: tool for tool in offered}

    return Turn(
        text=with_escapes_resolved(
            _BETWEEN_WHAT_IT_SAID.join(
                block.text for block in message.content if block.type == TEXT_TYPE
            )
        ),
        reasoning=_BETWEEN_WHAT_IT_SAID.join(
            block.thinking for block in message.content if block.type == THINKING_TYPE
        ),
        tool_calls=[
            ToolCall(
                id=block.id,
                name=block.name,
                arguments=_arguments_as_written(
                    declared.get(block.name),
                    _with_parameters_recovered(declared.get(block.name), block.name,
                                               dict(block.input or {}))
                )
            )
            for block in message.content
            if block.type == TOOL_USE_TYPE
        ],
        input_tokens=_every_input_token(message.usage),
        output_tokens=message.usage.output_tokens,
        # Both nullable on the SDK's `Usage` and read as zero here: the API
        # omits them where nothing was cached, and "no cache was used" is a
        # measured zero rather than an absence a caller should have to decide
        # about.
        cache_read_tokens=message.usage.cache_read_input_tokens or 0,
        cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
        verbatim=None if bound_to is None else Verbatim(
            blocks=tuple(block.model_dump(mode="json", exclude_none=True)
                         for block in message.content),
            bound_to=bound_to,
            dropped=_thoughts_dropped_from(message)
        )
    )


def _thoughts_dropped_from(message: Message) -> int:
    """How many thoughts the API left out of the request this answers, as its
    `input_transformations` lists them - a field the SDK does not type, so read
    from what it keeps beside the typed ones. Every kind of drop is counted,
    whatever its reason: a sample whose thoughts were dropped measured less
    than it was sent."""
    listed = (message.model_extra or {}).get(INPUT_TRANSFORMATIONS_KEY) or []

    return sum(1 for entry in listed
               if isinstance(entry, dict) and entry.get(TYPE_FIELD) == THINKING_DROPPED_TYPE)


def _every_input_token(usage: Usage) -> int:
    """Every token the model read, cached or not - a turn's input, as OTel counts it.

    Anthropic's `input_tokens` is only the uncached remainder once either cache
    count is non-zero, and the whole prompt is the three of them summed. A turn
    carries the sum, with the cache counts as parts of it, so no reader of a
    turn adds them on top of a remainder or charges the cached part twice.
    """
    return (usage.input_tokens
            + (usage.cache_read_input_tokens or 0)
            + (usage.cache_creation_input_tokens or 0))


def what_it_cost(message: Message) -> Turn:
    """What an attempt was billed, with nothing to show for it.

    A `Turn` rather than a second shape for spend, so that whoever keeps a
    budget charges this the way it charges an answer - one arithmetic over a
    turn's counts instead of two to keep in agreement. Empty of content on
    purpose: the part the model managed to write is not an answer and nothing
    should be able to mistake it for one, while what it cost is a fact the
    caller has to have. No tool calls for the same reason - an attempt that
    carried nothing asked for nothing, and a call count that moved here would
    bound the wrong thing.

    Read off the same four fields `to_turn` reads, and deliberately not by
    calling it: that builds a turn out of the content, which is exactly what
    this one must not carry.
    """
    return Turn(
        text="",
        tool_calls=[],
        input_tokens=_every_input_token(message.usage),
        output_tokens=message.usage.output_tokens,
        cache_read_tokens=message.usage.cache_read_input_tokens or 0,
        cache_write_tokens=message.usage.cache_creation_input_tokens or 0
    )


def _arguments_as_written(offer: ToolDefinition | None,
                          asked_for: dict[str, Any]) -> dict[str, Any]:
    """One request's arguments, with any character the model escaped in its
    prose written out.

    Only the arguments `offer` declares prose (`ToolDefinition.prose`), and
    every string in them however deeply the tool's schema nests it: the case
    this was written for is one sentence inside a list of them, and arguments
    repaired only at the top level would leave the escape standing in the
    record. Every other argument is left exactly as the model wrote it, since a
    file's contents, a search pattern or a path repaired as prose is no longer
    what the model asked for - and nothing would show it.
    """
    if offer is None:
        return asked_for

    return {name: _as_written(value)
            if name in offer.prose and not _is_json_text(offer, name, value) else value
            for name, value in asked_for.items()}


def _is_json_text(offer: ToolDefinition, name: str, value: Any) -> bool:
    """Whether `value` is the text of an array or an object the tool takes there. Its
    escapes are JSON's own, read where the text is (`agent_runtime.fitting`): resolved
    before that, an escaped quote ends the string it stands in."""
    declared = offer.properties.get(name, {}).get(TYPE_KEY)

    return isinstance(value, str) and isinstance(declared, str) and declared in _DECODED_AS


def _as_written(value: Any) -> Any:
    """One prose argument, with every string in it repaired.

    Strings only. A number, a boolean and a null are not things a model escapes
    a character into, and a walk that reached every value rather than every
    string would hand a tool a confidence it could no longer compare.
    """
    if isinstance(value, str):
        return with_escapes_resolved(value)

    if isinstance(value, list):
        return [_as_written(item) for item in value]

    if isinstance(value, dict):
        return {name: _as_written(item) for name, item in value.items()}

    return value


def _with_parameters_recovered(offer: ToolDefinition | None,
                               tool: str,
                               asked_for: dict[str, Any]) -> dict[str, Any]:
    """One request's arguments, with one written in tag form inside another
    given back to the argument it names.

    A real answer, five Code-Fix submissions across two paid runs and every one
    the same: the model closes the prose with `</explanation>`, opens
    `<parameter name="files">`, and writes the whole patch as JSON inside the
    explanation string - while the `files` argument that arrives properly
    holds a phrase pointing at it. Tool arguments in this model's own call
    syntax, in the middle of a JSON one. Nothing was lost and nothing was wrong
    with the fix; what it cost was the run, resubmitting an answer written
    correctly the first time, or worse, a pointer like `(see above)` written to
    a branch as a module.

    Repaired rather than refused: the wrapping was wrong and the answer was
    not. Here rather than in the agent that met it, because the syntax is this
    vendor's model's and any agent's argument can carry it.

    Given back only where all of these hold, because anything less turns prose
    that mentions a tag into a call nobody made:
    - the offered tool declares the name the tag gives, and declares it an
      array or an object - a value a model writes as JSON at all;
    - what follows the tag decodes as that type, so a JSON object written where
      the tool takes a list leaves a readable list alone;
    - the tag comes straight after a closing tag - of the argument it was in,
      or of an earlier parameter written the same way - which is how the slip
      reads every time it has been seen. A tag opened mid-sentence is something
      the prose says.
    Every tag in an argument is tried, in order, so an earlier tag for some
    other parameter does not hide the one that carries the value; the first
    that holds is given back. Its value replaces what arrived under that name
    rather than joining it: the two describe the same thing, and the one in the
    tag is the one the model elided. The argument it was written inside keeps
    everything before that tag, less the closing tag of its own name.

    Untouched where nothing holds - which is not the rare case it reads as: a
    patch written into prose carries the files' own newlines, so it is often
    not JSON at all. What arrived is then what the agent reads, and its own
    checks are what catch it.

    Said at WARNING each time it is made, naming the tool, the argument given
    back and the one it was written inside. The repaired call is what the
    transcript echoes and the replay log keeps, so nothing else shows the model
    slipped - and a model that starts slipping more often is worth seeing.
    """
    if offer is None:
        return asked_for

    for name, value in asked_for.items():
        if not isinstance(value, str):
            continue

        for opens in _every_opening_in(value):
            other, named, written = value[opens + len(_A_PARAMETER_OPENS):].partition(
                _ITS_NAME_ENDS
            )
            before = value[:opens]

            if not named or other == name or not _A_CLOSING_TAG_ENDS_IT.search(before):
                continue

            recovered = _a_value_of_its_declared_type(offer, other, written)

            if recovered is None:
                continue

            logger.warning("tool argument recovered from tag form",
                           extra={"tool": tool, "argument": other, "written_inside": name})

            return {
                **asked_for,
                name: before.strip().removesuffix(f"</{name}>").strip(),
                other: recovered
            }

    return asked_for


def _every_opening_in(value: str) -> list[int]:
    """Where each parameter's opening tag starts in `value`, in order."""
    found: list[int] = []
    at = value.find(_A_PARAMETER_OPENS)

    while at != -1:
        found.append(at)
        at = value.find(_A_PARAMETER_OPENS, at + 1)

    return found


def _a_value_of_its_declared_type(offer: ToolDefinition, argument: str, written: str) -> Any:
    """The value written at the start of `written`, where `offer` declares
    `argument` an array or an object and that is what it decodes as - or `None`.

    Trailing text after it is tolerated, which is what `raw_decode` buys: a
    model that closed the tag, or wrote another paragraph after it, still
    wrote the value.
    """
    declared = offer.properties.get(argument, {}).get(TYPE_KEY)
    decoded_as = _DECODED_AS.get(declared) if isinstance(declared, str) else None

    if decoded_as is None:
        return None

    try:
        decoded, _ = json.JSONDecoder().raw_decode(written.strip())
    except ValueError:
        return None

    return decoded if isinstance(decoded, decoded_as) else None


def _a_message_for(exchange: Ask | Turn | ToolResults) -> MessageParam:
    """One entry of a transcript, as the one message it becomes.

    One message per entry, never more: `ToolResults` already holds every
    result of a turn, so the grouping the API requires is carried by the type
    rather than reconstructed here.
    """
    if isinstance(exchange, Ask):
        if exchange.cached:
            # Only a block can carry the mark; an Ask that is not marked stays
            # the plain string it always was, so no request already recorded
            # changes by a byte.
            return {
                ROLE_KEY: USER_ROLE,
                CONTENT_KEY: [TextBlockParam(type=TEXT_TYPE, text=exchange.text,
                                             cache_control=EPHEMERAL_CACHE)]
            }

        return {ROLE_KEY: USER_ROLE, CONTENT_KEY: exchange.text}

    if isinstance(exchange, ToolResults):
        return {
            ROLE_KEY: USER_ROLE,
            CONTENT_KEY: [_a_result_block_for(result) for result in exchange.results]
        }

    if not exchange.tool_calls:
        # A turn of words alone goes back as its words. Sent as its calls -
        # none - it would be a message with nothing in it, which the API
        # refuses; and one with no words either still has to carry something.
        return {
            ROLE_KEY: ASSISTANT_ROLE,
            CONTENT_KEY: [
                TextBlockParam(type=TEXT_TYPE, text=exchange.text or _A_TURN_THAT_SAID_NOTHING)
            ]
        }

    return {
        ROLE_KEY: ASSISTANT_ROLE,
        CONTENT_KEY: [_a_tool_use_block_for(call) for call in exchange.tool_calls]
    }


def _a_result_block_for(result: ToolResult) -> ToolResultBlockParam:
    """What one tool produced, labelled with the call it answers.

    `is_error` is sent only when the tool actually failed. Marking every result
    would have the model treating each log window it retrieved as something to
    recover from.
    """
    block: ToolResultBlockParam = {
        TYPE_FIELD: TOOL_RESULT_TYPE,
        TOOL_USE_ID_KEY: result.call_id,
        CONTENT_KEY: result.content
    }
    if result.failed:
        block[IS_ERROR_KEY] = True

    return block


def _a_tool_use_block_for(call: ToolCall) -> ToolUseBlockParam:
    """One request the model made, sent back to it as part of its own turn.

    The model's turn has to be replayed for its results to mean anything - a
    result answers a request by id, and an id the conversation never issued
    answers nothing. As the model wrote it, where Argus read a text in it.
    """
    return {
        TYPE_FIELD: TOOL_USE_TYPE,
        ID_KEY: call.id,
        NAME_KEY: call.name,
        INPUT_KEY: call.arguments if call.as_written is None else call.as_written
    }
