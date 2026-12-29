"""The repository channels Code-Fix is offered, and what answering one comes to.

Four ways of reading somebody else's source - two searches, a listing and a
read. Each is the read tier's, which serves the Investigator's reads as well:
what a channel says to a model is the server's to declare (MCP, `tools/list`),
so it is written once, beside the code that answers it there. What is held here
is which of them Code-Fix offers for each way a deployment finds source, and
the code that serves a call when the model makes one.

The answering tools are not here. `submit_fix`, `report_nothing_to_change` and
`answer_question` end the conversation rather than feeding it, they retrieve
nothing, and what is written about them is the shape of an answer - so they stay
in `prompting`, beside the brief and the schema that reads them back.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from typing import Final

from agent_runtime import ToolCall, ToolDefinition, ToolResult, fenced, served_by_name
from fix_contract import SourceSearched
from target_repository import CodeSearch

from codefix_agent.prompting import ANSWER_QUESTION, REPORT_NOTHING_TO_CHANGE, SUBMIT_FIX
from codefix_agent.repository_at import RepositoryAt
from codefix_agent.retrieval import FileNotice

SEARCH_TOOL: Final = "search_repository"
SEARCH_BY_MEANING_TOOL: Final = "search_repository_by_meaning"
LIST_FILES_TOOL: Final = "list_repository_files"
READ_FILE_TOOL: Final = "read_repository_file"

PATH_ARGUMENT: Final = "path"
QUERY_ARGUMENT: Final = "query"
DESCRIPTION_ARGUMENT: Final = "description"
# The two arguments every read-tier tool held here is asked by that its model
# never chooses, so they are filled in here and never offered. The service is the
# one the incident is on, which says whose repository is read. The ref is the
# commit a fix is cut from - the deployed branch's, read once before anything
# else.
SERVICE_ARGUMENT: Final = "service"
REF_ARGUMENT: Final = "ref"

logger = logging.getLogger(__name__)


def _held(*names: str) -> Mapping[str, Collection[str]]:
    return {name: frozenset({SERVICE_ARGUMENT, REF_ARGUMENT}) for name in names}


# The read tier's tools Code-Fix holds, for each way a deployment finds source,
# in the order they are offered. Both implementations stay present whichever is
# chosen - what configuration decides is what the model is *offered*, not what
# this module can do - so a benchmark run comparing retrievers runs the same
# code either way.
#
# The order is no instruction: what to read first is the brief's to say, and it
# says to read what the investigation named before searching. It is kept because
# a replay compares the tools a request offers, in their order, with those it was
# recorded with.
READ_TIER_HELD: Final[Mapping[CodeSearch, Mapping[str, Collection[str]]]] = {
    CodeSearch.GREP: _held(SEARCH_TOOL, LIST_FILES_TOOL, READ_FILE_TOOL),
    CodeSearch.MEANING: _held(SEARCH_BY_MEANING_TOOL, LIST_FILES_TOOL, READ_FILE_TOOL),
    CodeSearch.BOTH: _held(
        SEARCH_TOOL, SEARCH_BY_MEANING_TOOL, LIST_FILES_TOOL, READ_FILE_TOOL
    )
}


def tools_for(read_tier: Sequence[ToolDefinition]) -> list[ToolDefinition]:
    """The tools the model is offered, in the order it meets them: the reads
    `read_tier` serves, as the tier declares them, and the three ways to
    answer."""
    return [
        *read_tier,
        SUBMIT_FIX,
        REPORT_NOTHING_TO_CHANGE,
        ANSWER_QUESTION
    ]


def the_answer_to(call: ToolCall, read: RepositoryAt, notice: FileNotice) -> ToolResult:
    """One tool call, answered from the repository at the commit `read` -
    including when answering it failed.

    Every read of the fix is made at that commit, so a call answered late in
    the conversation reads what one answered early did.

    `notice` is what is said beside a file read, where anything is: Argus's own
    sentence, so it follows the file outside its fence.

    A failure comes back as a result the model reads rather than as an
    exception the loop dies on. What it did wrong is usually recoverable in one
    turn, and what it cannot recover from it will simply fail to submit after,
    which is already an answer this loop knows how to report.
    """
    try:
        return ToolResult(
            call_id=call.id,
            content=_what_it_came_to(call, read, notice)
        )
    except Exception as error:
        logger.warning("tool call failed", exc_info=True, extra={"tool": call.name})

        # The error's own words fenced too: a failure can carry the body of
        # whatever answered it.
        return ToolResult(
            call_id=call.id,
            content=f"{type(error).__name__}:\n{fenced(str(error))}",
            failed=True
        )


def _what_it_came_to(call: ToolCall, read: RepositoryAt, notice: FileNotice) -> str:
    """What the call came to, as the model reads it: what the repository
    returned fenced, as text written outside Argus, and Argus's own sentences -
    nothing found, no such tool - plain, so neither can pass for the other."""
    return served_by_name(call, {
        SEARCH_BY_MEANING_TOOL: lambda call: _searched_by_meaning(call, read),
        SEARCH_TOOL: lambda call: _searched(call, read),
        LIST_FILES_TOOL: lambda call: fenced("\n".join(read.paths())),
        READ_FILE_TOOL: lambda call: _a_file_read(call, read, notice)
    }, unknown=lambda call: f"there is no tool called {call.name}")


def _a_file_read(call: ToolCall, read: RepositoryAt, notice: FileNotice) -> str:
    path = str(call.arguments.get(PATH_ARGUMENT, ""))
    content = read.file(path)
    said = notice(path, content)

    return f"{fenced(content)}\n\n{said}" if said else fenced(content)


def _searched_by_meaning(call: ToolCall, read: RepositoryAt) -> str:
    searched = read.passages_like(str(call.arguments.get(DESCRIPTION_ARGUMENT, "")))

    # Answered in words for the reason the substring channel is, and with
    # more at stake: an index that holds nothing like this and one that was
    # never built are not the same answer, and a model left to guess picks
    # the reading that ends the work.
    return _what_was_searched(searched, between="\n\n", where_nothing_is=(
        "no passage in the repository reads like that - try describing the "
        "behaviour differently, or search for an exact string instead"
    ))


def _searched(call: ToolCall, read: RepositoryAt) -> str:
    searched = read.lines_matching(str(call.arguments.get(QUERY_ARGUMENT, "")))

    # Said rather than left as an empty answer. A model handed nothing
    # reads it as a tool that failed and tries again with the same query;
    # told the repository does not contain the string, it searches for
    # something else, which is the move that finds the file.
    return _what_was_searched(searched, between="\n",
                              where_nothing_is="no line in the repository matches that")


def _what_was_searched(searched: SourceSearched, *, between: str, where_nothing_is: str) -> str:
    """A search's answer as the model reads it: what the read tier says of it first and
    plain, and what it found fenced, as the repository's own words are - or, where it
    found nothing, `where_nothing_is`.

    What is said is never fenced with what was found: inside the fence it is one more
    line of retrieved text, which the model is told to take no instruction from. Where
    there was nothing to search it stands alone, since nothing was looked for in the
    repository and nothing can be said of what it holds.
    """
    said = [searched.said] if searched.said is not None else []

    if searched.found is None:
        return "\n\n".join(said)

    answer = fenced(between.join(searched.found)) if searched.found else where_nothing_is

    return "\n\n".join([*said, answer])
