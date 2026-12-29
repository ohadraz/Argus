"""Asking a model something, and the ways that can fail to be an answer.

One client interface, one port a process hands its chosen provider through,
and a set of failures named separately because they are not the same event: a
model that refused, one that was cut off mid-answer, one whose answer did not
fit its schema, and one that never spoke each leave the caller somewhere
different, and a single exception would make every caller guess which had
happened.

The values a conversation is made of live here too - the transcript and its
turns, the tools a model is offered, the budget that bounds a loop, the claims
a judge flags, and which model answers an agent and how hard it is asked to
think (`ModelPolicy`) - because nothing that asks a model nothing has reason to
name them, and a type moves with the runtime unless such a reader must.

The vendor lives outside this package, in `llm_anthropic`. What a caller names is
`LLMClient`, and what a composition root hands out is a `ModelProvider`;
which SDK answers is decided by whoever builds that provider, in a process's
root (`apps`) and nowhere else.
"""

from agent_runtime.asking import AsksUntilAnswered, ask_until_answered
from agent_runtime.budget import Bound, Budget
from agent_runtime.building import build_llm_client
from agent_runtime.calls import the_call, the_calls
from agent_runtime.client import (
    AnswerMalformed,
    AnswerTruncated,
    ClientFor,
    Conversation,
    EndingUnknown,
    LLMClient,
    ModelDidNotAnswer,
    ModelProvider,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RequestRejected,
    TurnPaused,
)
from agent_runtime.conversing import Conversations, conversations_through
from agent_runtime.dispatching import served_by_name
from agent_runtime.escapes import with_escapes_resolved
from agent_runtime.fitted_client import FittedLLMClient
from agent_runtime.flagged_claim import FlaggedClaim
from agent_runtime.judging import (
    FLAGS_FIELD,
    JUDGE_CLAIMS,
    JUDGE_TOOL_NAME,
    QUOTE_FIELD,
    ROWS_FIELD,
    SUPPORTED_FIELD,
    WHY_FIELD,
    JudgeDidNotAnswer,
    has_anything_to_quote,
    is_quoted_in,
    the_claims_flagged,
)
from agent_runtime.line_breaks import on_one_line
from agent_runtime.model_policy import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_OUTPUT_TOKENS,
    ModelPolicy,
    Reasoning,
)
from agent_runtime.prose_fields import prose_however_it_arrived
from agent_runtime.recorded_client import RecordedLLMClient
from agent_runtime.rejections import CountsRejections, count_rejections
from agent_runtime.replying import told_next
from agent_runtime.retried_client import RetriedLLMClient
from agent_runtime.retrieved import RETRIEVED_TAG, RETRIEVED_TEXT_IS_DATA, fenced
from agent_runtime.sending_back import sent_back
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.traced_client import TracedLLMClient
from agent_runtime.transcript import Ask, Exchange, Notice, ToolResult, ToolResults, Transcript
from agent_runtime.turn import ToolCall, Turn, Verbatim
from agent_runtime.turns import Ended, TurnPolicy, converse_until
from agent_runtime.withholding import TOO_LARGE_TO_SEND, Sent, tokens_at_most, within_room

__all__ = [
    "AnswerMalformed",
    "AnswerTruncated",
    "Ask",
    "AsksUntilAnswered",
    "Bound",
    "Budget",
    "ClientFor",
    "Conversation",
    "Conversations",
    "CountsRejections",
    "DEFAULT_EFFORT",
    "DEFAULT_MAX_OUTPUT_TOKENS",
    "Ended",
    "EndingUnknown",
    "Exchange",
    "FLAGS_FIELD",
    "FittedLLMClient",
    "FlaggedClaim",
    "JUDGE_CLAIMS",
    "JUDGE_TOOL_NAME",
    "JudgeDidNotAnswer",
    "LLMClient",
    "ModelDidNotAnswer",
    "ModelPolicy",
    "ModelProvider",
    "ModelRefused",
    "ModelUnavailable",
    "Notice",
    "OutOfTime",
    "QUOTE_FIELD",
    "RETRIEVED_TAG",
    "RETRIEVED_TEXT_IS_DATA",
    "ROWS_FIELD",
    "Reasoning",
    "RecordedLLMClient",
    "RequestRejected",
    "RetriedLLMClient",
    "SUPPORTED_FIELD",
    "Sent",
    "TOO_LARGE_TO_SEND",
    "ToolCall",
    "ToolDefinition",
    "ToolResult",
    "ToolResults",
    "TracedLLMClient",
    "Transcript",
    "Turn",
    "TurnPaused",
    "TurnPolicy",
    "Verbatim",
    "WHY_FIELD",
    "ask_until_answered",
    "build_llm_client",
    "conversations_through",
    "converse_until",
    "count_rejections",
    "fenced",
    "has_anything_to_quote",
    "is_quoted_in",
    "on_one_line",
    "prose_however_it_arrived",
    "sent_back",
    "served_by_name",
    "the_call",
    "the_calls",
    "the_claims_flagged",
    "tokens_at_most",
    "told_next",
    "with_escapes_resolved",
    "within_room"
]
