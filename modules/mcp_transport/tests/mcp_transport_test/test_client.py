"""How a list of tools arrives in pages, where no session is held.

What a client promises over a held session, against a real MCP server this suite
can take away and put back, is `component/test_transport.py`'s.
"""

from __future__ import annotations

import asyncio

import pytest
from argus_testkit.assertions import the_answer_was
from argus_testkit.scenario import Scenario
from mcp.types import ListToolsResult, Tool
from mcp_transport import every_tool_listed


@pytest.mark.unit
def test_a_list_of_tools_in_pages_is_read_to_its_last_page() -> None:
    # MCP pages `tools/list`: an answer naming a next cursor has more to come,
    # and a client stopping at the first page offers the model a part of what
    # the server serves.
    some_pages = {
        None: ListToolsResult(tools=[_a_listed_tool("first"), _a_listed_tool("second")],
                              next_cursor="after-second"),
        "after-second": ListToolsResult(tools=[_a_listed_tool("third")])
    }

    async def page(cursor: str | None) -> ListToolsResult:
        return some_pages[cursor]

    Scenario() \
        .when(
            lambda: [tool.name for tool in asyncio.run(every_tool_listed(page))]
        ) \
        .then(
            the_answer_was(["first", "second", "third"])
        )


def _a_listed_tool(name: str) -> Tool:
    return Tool(name=name, description="dont care what it does",
                input_schema={"type": "object", "properties": {}})
