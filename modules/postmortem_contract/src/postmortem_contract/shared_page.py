"""What is said of a response that was other incidents' as well."""

from __future__ import annotations


def the_shared_page_said(others: int) -> str | None:
    """The line saying the on-call incident was also about `others` more of Argus's, or
    `None` where it was about none.

    Nothing says how the people on it divided their attention, so its minutes are
    reported in full on each, and a reader adding write-ups up counts them twice unless
    each says so. The postmortem says it beside its minutes and the synopsis beside its
    cost, both in these words."""
    if others == 0:
        return None

    return (f"Shared page: the on-call incident this one was paged under was also about "
            f"{others} other incident{'s' if others != 1 else ''}, so the engineer minutes "
            f"are its whole response rather than this incident's share")
