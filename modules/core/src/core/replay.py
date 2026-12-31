"""Every call a walk makes out of its process, written down (spec §4 principle 6).

The three records Argus keeps are not the same record. The incident tables say
what it *concluded* - which candidate was blamed, what was done, where the
incident ended. The event stream (`incident_events`) says what it *did*, in order,
for a human to read. This says what it *spent*: one row per call that left the
process, carrying the request that was sent and the answer that came back.

The distinction that earns it a table of its own is granularity and audience.
An event is a sentence about the investigation and is read by a page; an entry
here is a call and is read by the eval tier, which needs to re-examine a run
without re-spending the tokens or re-hitting the systems that produced it. That
is only possible if the entry stands in *for* the call rather than describing
it, which is why the payloads are never summarised: stored whole, or - for a
model call continuing the one before it - as the entry it continues and what it
added (`the_transcript_of`). A lookup's answer alone may be summed (`CallType`).

Shaped after `incident_events` throughout, because the two solve the same problem:
something must be written down about work that must not depend on the writing
succeeding. `Recorder` is that package's `Publisher`, `record` is its `publish`,
and `Replay` is its `Narrator` - an incident bound once so that nothing below
has to carry an id it has no other use for.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from enum import StrEnum
from typing import Any, Final, Protocol

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

from core.ids import UuidStr, new_id
from core.telemetry import ARGUS_INCIDENT_ID
from core.timestamps import utc_now

logger = logging.getLogger(__name__)

# Whatever a tool call was handed or answered, as the JSON the log holds: a
# model as its own JSON, and a list, a tuple or a mapping of them as theirs.
# Asked of the value rather than of a declared type, because a receipt is kept
# of calls of every shape and one adapter is what serves them all.
_AS_JSON: Final[TypeAdapter[Any]] = TypeAdapter(Any)

# Where a model call's request holds its conversation: whole, or as the call it
# continues and what it added (`the_transcript_of`).
TRANSCRIPT_KEY: Final = "transcript"
CONTINUES_KEY: Final = "continues"
ADDED_KEY: Final = "added"


class CallType(StrEnum):
    """What kind of thing was called (spec §11.1's `call_type`).

    Three, because there are three ways out of a walk: a model answers, a tool
    server does, and a source the worker asks itself for a write-up does - the
    on-call platform, the payments, the pay bands and the exchange rates. They
    are distinguished rather than merged because what it means to replay them
    differs. A model call is charged for and is non-deterministic, and a tool
    call is neither and is re-runnable against a system that may have moved on.
    A lookup is kept for the cost to be worked out from again, and may be
    summed: a stretch's takings stand for its charges, which no replay can list.

    A call that failed is kept where nothing else would say so: a model's, and a
    source's. A tool's refusal is in what the model that asked was told next.
    """

    LLM = "llm"
    MCP = "mcp"
    LOOKUP = "lookup"


class ReplayEntry(BaseModel):
    """One call out of this process, and everything needed to stand in for it.

    `request` and `response` are never summarised, but for a lookup's answer:
    stored whole, or - for a model call continuing the one before it - as the
    entry it continues and the exchanges it added, read back whole by
    `the_transcript_of`. A summary
    answers questions someone thought of when they wrote it; the point of this
    table is the question nobody thought of yet, asked months later against a
    run nobody wants to pay for twice.

    `target` names what was called - the model id, the tool, or the source by its
    role and what it was asked - and is a plain
    string rather than an enum: what Argus can call is configuration, and a
    vocabulary here would need a migration every time a model is switched.

    What a call *cost* is deliberately not here. No API returns a price, so any
    figure would come from a rate card copied into this repo - correct until
    the vendor changes it, wrong silently afterwards, and wrong in a column
    someone would later sum with confidence. The token counts are the durable fact,
    said beside `response` as well as in it, so that what sums them reads no field
    of a payload; `None` for a call to anything but a model, and for one that failed
    before the model could say. A price is a rate applied to them by whoever is
    asking, at whatever the rate is then.

    `at` is taken here rather than accepted, as an event's is: the moment
    belongs to the call, not to whenever a row reached the database.

    How long the call took is not here either. A replay stands in for a call
    rather than re-timing it, so a duration is nothing a replay can use - it is
    telemetry, and the call's span carries it.
    """

    id: UuidStr = Field(default_factory=new_id)
    incident_id: UuidStr
    call_type: CallType
    target: str
    request: dict[str, JsonValue]
    response: dict[str, JsonValue]
    input_tokens: int | None = None
    output_tokens: int | None = None
    at: datetime = Field(default_factory=utc_now)


class Recorder(Protocol):
    """Where an entry goes. Says nothing about how it gets there.

    A database today, and whatever an eval harness wants tomorrow. The point of
    the Protocol is that the instrumented client handing entries over cannot
    tell which, and so never grows a reason to care.
    """

    # Positional-only, as `Publisher` is: a recorder is called with the entry
    # and nothing else, so any single-argument function is one whatever it
    # named its parameter.
    def __call__(self, entry: ReplayEntry, /) -> None: ...


def record(entry: ReplayEntry, recorder: Recorder) -> bool:
    """Hands one entry to a recorder, and fails only for a lost run.

    The swallowed exception `publish` has, for the same reason and with the
    same narrow licence: the receipt is never part of the work. An incident that
    would have resolved must resolve even when nothing could write down what it
    spent, so a recorder having a bad day costs the log a row and costs the
    investigation nothing. A write refused for a lost run is no bad day, and
    `RunLost` is let by: a walk that went on would pay for answers whoever
    holds the run now is paying for too.

    Logged at warning rather than silently, so a log that has stopped recording
    is discoverable before an eval run is planned around rows that are not
    there.

    Answers whether the recorder took it, so a later entry continues only one
    that was written.
    """
    try:
        recorder(entry)
    except Exception:
        _say_unrecorded(entry.call_type, entry.target, entry.incident_id)

        return False

    return True


def _say_unrecorded(call_type: CallType, target: str, incident_id: str) -> None:
    """Logs that a call went unrecorded, with the failure that stopped it."""
    logger.warning("call could not be recorded", exc_info=True, extra={
        "call_type": call_type,
        "target": target,
        ARGUS_INCIDENT_ID: incident_id
    })


class Replay:
    """Every call one incident made, recorded in one place.

    The incident is bound here rather than passed at each call, which is the
    whole reason this class exists. An `LLMClient`'s business is talking to a
    model; an incident id in its signature would be Argus's domain reaching
    into an adapter, and one call site forgetting to pass it would orphan a row
    nothing can join back to the run it belongs to.

    Nothing here can fail, exactly as `Narrator` cannot: `record` swallows a
    recorder's exception. The recorder has no default: a receipt nobody keeps
    is a call nobody can replay, and nothing would say so.
    """

    def __init__(self, incident_id: str, recorder: Recorder) -> None:
        self._incident_id = incident_id
        self._recorder = recorder

    def record(self,
               call_type: CallType,
               target: str,
               request: dict[str, JsonValue],
               response: dict[str, JsonValue],
               *,
               input_tokens: int | None = None,
               output_tokens: int | None = None) -> str | None:
        """Writes down one call this incident made, answering the entry's id -
        or `None` where the recorder did not take it.

        Keyword arguments by shape rather than convention: four values of which
        two are dictionaries is exactly the signature a positional call gets
        subtly wrong, and a request stored as a response is a row that reads
        correctly and replays nothing. The two token counts are a model call's
        alone, and are left out for any other.

        A request or a response that is not JSON is unrecorded too, as a
        recorder's refusal is: the entry that cannot hold it is built inside the
        same promise, that the receipt cannot fail the call but for a lost run.
        """
        try:
            entry = ReplayEntry(
                incident_id=self._incident_id,
                call_type=call_type,
                target=target,
                request=request,
                response=response,
                input_tokens=input_tokens,
                output_tokens=output_tokens
            )
        except ValidationError:
            _say_unrecorded(call_type, target, self._incident_id)

            return None

        return entry.id if record(entry, self._recorder) else None


class Receipts:
    """What keeps the receipt of every call to a tool server, for the incident
    whose run is held as the call is answered.

    One for the process, handed to both tiers' clients, which file here from the
    one line every tool call passes: a caller that had to keep its own would be
    one more that could forget to.

    `incident` says whose run is held now, by the incident's id, or `None`
    between runs - `Holding.current_incident`. Asked at each call, because one
    client serves every run its process walks.
    """

    def __init__(self, incident: Callable[[], str | None], recorder: Recorder) -> None:
        self._incident = incident
        self._recorder = recorder

    def keep(self, tool: str, arguments: Mapping[str, object], answer: object) -> None:
        """Files one answered call: the tool by its server's name for it, the
        arguments by the names it was asked them by, and the answer as it came
        back - the last two as JSON, since the log holds nothing else.

        Files nothing where no run is held: the call was made for no incident,
        and there is none to file it under. And the receipt cannot fail the call
        but for a lost run: a recorder that could not write costs the log a row
        and nothing else (`record`).
        """
        incident_id = self._incident()

        if incident_id is None:
            return

        Replay(incident_id, self._recorder).record(
            call_type=CallType.MCP,
            target=tool,
            request={"arguments": as_recorded(arguments)},
            response={"answer": as_recorded(answer)}
        )


def the_transcript_of(request: Mapping[str, JsonValue],
                      earlier: Mapping[str, Mapping[str, JsonValue]]) -> list[JsonValue]:
    """The whole conversation a recorded model call was asked, as JSON.

    A call is recorded whole (`TRANSCRIPT_KEY`), or - where it continued the
    call recorded before it - as that call's id (`CONTINUES_KEY`) and what it
    added (`ADDED_KEY`), so a conversation's opening is stored once rather
    than once per turn. `earlier` is the incident's requests by entry id.

    Raises `ValueError` naming an entry a call continues that `earlier` does
    not hold, or a key holding what it never holds - a transcript or what was
    added that is not a list, an entry continued that is not an id: a
    transcript read short or askew would be a question nobody asked.
    """
    if TRANSCRIPT_KEY in request:
        return _the_list_under(TRANSCRIPT_KEY, request)

    continued = request[CONTINUES_KEY]

    if not isinstance(continued, str):
        raise ValueError(f"the call continues {continued!r}, which is not an entry's id")

    if continued not in earlier:
        raise ValueError(f"the call continues entry {continued}, which is not among those given")

    return [*the_transcript_of(earlier[continued], earlier), *_the_list_under(ADDED_KEY, request)]


def _the_list_under(key: str, request: Mapping[str, JsonValue]) -> list[JsonValue]:
    """What `request` holds under `key`, which is a list or no transcript."""
    held = request[key]

    if not isinstance(held, list):
        raise ValueError(f"the call's {key} is {type(held).__name__}, where a list is held")

    return list(held)


def as_recorded(value: object) -> JsonValue:
    """A value as the log holds it: its JSON, and its `repr` for anything with
    none - a receipt that could not be written would be a call costing the log
    a row for a reason nobody chose."""
    recorded: JsonValue = _AS_JSON.dump_python(value, mode="json", fallback=repr)

    return recorded
