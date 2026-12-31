"""How a tool call fails, and what of a failure crosses the wire.

A failed call is one of three things to whoever made it: a tool that answered
with a failure (`McpToolError`), a server no session could be had to
(`McpUnreachable`), or a change sent whose answer never came
(`LostAfterSending`). Which failures prove a call never ran is here too
(`never_sent`), since what the retry does turns on it, and so are the two places
the server writes a tool's failure and the client reads it back.
"""

from __future__ import annotations

from typing import Final

from core.telemetry import ERROR_TYPE
from mcp.shared.exceptions import MCPError
from mcp.types import INVALID_REQUEST
from mitigation_contract import ChangeRefusal
from opentelemetry.trace import Span, Status, StatusCode

# The MCP SDK's answer to a request a server turned away as made over a session
# it does not hold - a server restarted beneath a held session answers 404
# before the request reaches anything that could run it. The one failure after
# sending that proves the tool never ran. Two spellings of it, both under
# JSON-RPC's invalid-request code: the server's own error body, which the client
# hands on as it came (mcp 2.3.0, `server/streamable_http_manager.py`,
# `_error_response("Session not found", 404)`; `client/streamable_http.py`
# forwards a JSON-RPC error body), and the client's own words for a 404 that
# carried none. Pinned to that SDK version: its words, as much as its code, are
# what is matched - the code alone is every invalid request there is.
SESSION_GONE_CODE: Final = INVALID_REQUEST
SESSION_NOT_FOUND_WORDS: Final = "Session not found"
SESSION_TERMINATED_WORDS: Final = "Session terminated"

# What a server puts in front of the words of a tool that raised, the tool's
# name in it; the words after it are the tool's. The MCP SDK's own spelling,
# which `TracedMCPServer` keeps: since mcp 2.1 the SDK withholds a crashed
# tool's words, and these are what a person reads of why a change was refused.
TOOL_ERROR_PREFIX: Final = "Error executing tool {name}: "

# Where in an error result's structured content a write tool's refusal
# (`mitigation_contract.ChangeRefusal`) is said, written by the server's catch
# (`TracedMCPServer`) and read by the client's (`McpClient`) - beside the words
# rather than inside them, so nothing finds it by reading substrings. Prefixed
# with the project's name, as MCP asks of a key that is not its own.
REFUSAL_KEY: Final = "argus/refusal"


class McpToolError(RuntimeError):
    """A tool was reached, and it reported a failure.

    Its own type because the retry is built on the distinction: a server that
    said no has been reached, and a second session would carry the same answer.
    Every other failure means the connection, not the answer.

    `refusal` is the refusal the tool answered with (`mitigation_contract.ChangeRefusal`),
    whole - which it was, what the refused call left behind, whether that is all
    of it - or `None` for a tool that failed without one, which said nothing
    about the estate. The client reads it only for what the retry turns on; what
    a refusal means is its tier's client's to say, as the domain's `ChangeRefused`.
    """

    def __init__(self, said: str, refusal: ChangeRefusal | None = None) -> None:
        super().__init__(said)
        self.refusal = refusal


class McpUnreachable(RuntimeError):
    """No session to the server could be had at all: it is not there, or it speaks
    another contract than this process does.

    Not a refusal saying a platform did not answer, and the difference is what
    a caller does next. If no session can be had, every action is unavailable
    whatever platform it acts through and there is nothing left to narrow to; if
    a platform is down, the actions on the other platform are still there to be
    tried.
    """


class LostAfterSending(RuntimeError):
    """A change was sent, and no answer came back.

    Neither a tool's refusal - nothing answered - nor an unreachable server -
    something was reached, and may be carrying the call out still. A restart
    and a discard leave no mark a second asking could find, so asking again is
    a second restart; what a caller is told instead is that nothing can say
    whether the call was carried out, and the tool is named for whoever reads
    why.

    Never raised for a read (`Asking.READ`), which changes nothing. Raised for
    a change asked once where the failure does not prove the call never ran
    (`never_sent`); and for any change whose first asking may have been sent
    and whose second ended in neither an answer nor an answer about the world
    (somebody's change since, `RunLost`); and for any change whose second
    asking failed without proving it never ran.
    """


class NothingSent(McpUnreachable):
    """No session to send a call over, said before anything was sent.

    An `McpUnreachable` to every caller; its own type because it is one of the
    two failures that prove a call never ran (`never_sent`).
    """


def never_sent(failed: Exception) -> bool:
    """Whether a failed call is one that certainly never reached its tool.

    Two failures prove it: there was no session to send it over, or the server
    turned it away as made over a session it does not hold - "Session not
    found", or the SDK's "Session terminated" where the server's 404 said
    nothing, which a server restarted beneath a held session answers before
    any tool is asked anything. Any other failure may have come after the tool
    began, a read that timed out among them.
    """
    if isinstance(failed, NothingSent):
        return True

    return (
        isinstance(failed, MCPError)
        and failed.error.code == SESSION_GONE_CODE
        and failed.error.message in (SESSION_NOT_FOUND_WORDS, SESSION_TERMINATED_WORDS)
    )


def said_on(span: Span, error: BaseException) -> None:
    """A failed call, said on its span as the class of what went wrong.

    The class rather than the message, as `error.type` asks: which of the ways
    a call can fail this was is what a reader of a trace filters on, and the
    wording belongs to whoever raised it.
    """
    span.set_attribute(ERROR_TYPE, type(error).__name__)
    span.set_status(Status(StatusCode.ERROR, str(error)))
