from __future__ import annotations

from typing import Any

from pydantic import BaseModel, model_validator


class ToolCall(BaseModel):
    """One thing the model asked to have run, and how to answer it.

    All three fields are needed to complete the round trip. `name` picks the
    function, `arguments` are what to call it with, and `id` is what the
    result has to be labelled with on the way back - a result sent without it
    answers nothing, and the model waits for a reply that never comes.

    `arguments` is a plain mapping rather than a typed payload because what is
    valid depends on which tool was named, and that is the dispatcher's
    business. Validating it here would mean this module knowing every tool.
    """

    id: str
    name: str
    arguments: dict[str, Any]


class Turn(BaseModel):
    """One reply from the model, as the loop that drives it reads.

    Not the SDK's `Message` passed along. A caller dispatches on this, counts
    a budget from it, and narrates it, and none of those should be written
    against a vendor's response shape - the loop would then break on a field
    Anthropic renamed rather than on anything Argus got wrong.

    There is deliberately no `stop_reason` here. "Did the model ask for
    something" is `bool(turn.tool_calls)`, which is the question a loop
    actually has; the stop reasons that mean something else - a refusal, a
    truncated answer - are failures the adapter raises rather than states a
    caller has to interpret.

    Nothing here knows how to build one from a vendor's response, and that is
    the point: reading a provider's payload is the adapter's work, and a domain
    model that imported an SDK to do it would make every module holding a
    `Turn` depend on whoever answered.

    Four token counts rather than two, because a prompt is not billed at one
    rate once caching is on. `input_tokens` is the whole prompt - every token
    the model read, cached or not, as OTel's convention counts input - and the
    two cache counts are parts of it: what was served from the cache, and what
    was written to it. So a total is `input_tokens` and `output_tokens`, and a
    reader adding the cache counts on top charges the cached part twice. The
    provider's own split, where it reports the uncached remainder instead, is
    its adapter's to sum.

    Recorded rather than priced. What the counts cost is a rate applied to
    them, and rates are the vendor's to change; the counts are what the model
    reported and stay true.
    """

    text: str
    # What the model was working through, kept apart from what it said. The
    # two are different kinds of thing: reasoning is the model revising
    # itself, and an account of an incident built from it would put discarded
    # conclusions in front of a human as held ones. It is carried anyway
    # because for a system whose product is judgement, why a wrong hypothesis
    # looked right is the most useful thing a later reader can have - and it
    # survives nowhere else once the response it arrived in is discarded.
    #
    # Recorded but never sent back. A transcript that echoed it would resend
    # it every turn for the rest of the conversation, on a loop whose prompt
    # is already most of its cost; what is wanted here is a receipt, not a
    # longer prompt. Empty where the model reasoned in the open or not at all.
    reasoning: str = ""
    tool_calls: list[ToolCall]
    input_tokens: int
    output_tokens: int
    # Parts of `input_tokens`, never additions to it. Zero rather than
    # optional: a turn that used no cache used none of it, which is a measured
    # quantity, and a column of counts should not make a reader decide what a
    # missing one meant. It is also what every turn of a run against a model or
    # a double that does not cache reports.
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    @model_validator(mode="after")
    def _the_cache_counts_are_parts_of_the_input(self) -> Turn:
        """Rejects a turn whose cached parts add up to more than its prompt.

        No provider can report one, and it is exactly the turn a producer
        still writing the uncached remainder as `input_tokens` builds - a
        handful of tokens against thousands cached - which every sum over it
        would then charge at a fraction of what was read. Refused where it is
        built, rather than counted quietly wrong wherever it is summed.
        """
        cached = self.cache_read_tokens + self.cache_write_tokens

        if cached > self.input_tokens:
            raise ValueError(
                "a turn's cache counts are parts of its input, so they cannot add up "
                f"to more than it - got input_tokens={self.input_tokens}, "
                f"cache_read_tokens={self.cache_read_tokens}, "
                f"cache_write_tokens={self.cache_write_tokens}"
            )

        return self
