"""Argus's side of a conversation as more than one of this module's suites
builds it."""

from __future__ import annotations

from core.models import Notice, ToolResult, ToolResults, Transcript


def a_result_then_a_notice(call_id: str, content: str, notice: str) -> Transcript:
    """One tool result answering `call_id`, then Argus's notice after it."""
    return [ToolResults(results=[ToolResult(call_id=call_id, content=content)]),
            Notice(text=notice)]
