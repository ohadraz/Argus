"""The pull request an answer names, held to the one the record holds: every
sentence of it, each as `grounded_writing.the_pull_request_named` writes one.

The brief names that pull request by its name and by its address, so any the
answer names is that one.
"""

from __future__ import annotations

from fix_contract import OpenedPullRequest
from grounded_writing import the_pull_request_named

from postmortem_writing.answer import SubmittedPostmortem


def with_the_pull_request_named(answer: SubmittedPostmortem,
                                pull_request: OpenedPullRequest | None) -> SubmittedPostmortem:
    """The answer with every pull request it names written as the record's,
    by its name - and as it was where the record holds none."""
    if pull_request is None:
        return answer

    return answer.with_each_sentence(lambda prose: the_pull_request_named(prose, pull_request))
