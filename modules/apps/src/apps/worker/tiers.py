"""Code-Fix, bound over the read tier and the write tier.

Code-Fix declares what it asks as ports of its own and installs neither tier's
client, so which tool answers each port is said here and nowhere else. A
function of its own, apart from `assembling`, because it is bound method by
method, and two pairs of those methods have one shape each: crossed, they pass
the type checker. A suite can hold those four where the binding is something it
can call.
"""

from __future__ import annotations

from agent_runtime import Conversations
from codefix_agent import CodeFix, ExplanationJudgeFor, FixSettings, RepositoryReaders
from core.replay import Recorder
from read_mcp_client import ReadTier
from target_repository import CodeSearch, RepositoryOf
from write_mcp_client import WriteTier


def fixes_over(read: ReadTier,
               write: WriteTier,
               settings: FixSettings,
               conversations: Conversations,
               recorder: Recorder,
               *,
               repository_of: RepositoryOf,
               code_search: CodeSearch,
               model: str,
               judge: ExplanationJudgeFor) -> CodeFix:
    """Code-Fix, over each tier it needs.

    Two tiers rather than one, because the two halves of proposing a fix are
    two tiers by design: the repository is *read* from the process that cannot
    write, and the branch and the proposal come from the one that can (§13).
    That split is the whole guarantee, and the two are typed apart, so a read
    bound to the write tier or a write to the read tier is a type error rather
    than a refusal mid-fix. Two pairs of the read tier's own methods have one
    shape, and the type checker cannot tell a method from the other of its pair:
    the two searches, and the index's notice with the branch's head. This
    module's suite holds those four.

    `conversations` is how the model is reached, built over whichever provider
    the process chose, and `model` the one it asks, named in that provider's
    catalogue. `repository_of` answers which repository holds a service, or that
    Argus was given none, and `code_search` is the ways code is searched.
    `recorder` is where the model's calls are kept, and `judge` builds the
    explanation judge. Nothing here has a default: a binding that dropped the
    judge would send every fix out unjudged, one that dropped the recorder
    would leave nothing to say why a fix was written so, and nothing would
    notice.

    Built where a process starts, so the walk is handed something it can call
    with an incident rather than the means to build one.
    """
    return CodeFix(
        settings=settings,
        repository_of=repository_of,
        code_search=code_search,
        model=model,
        conversations=conversations,
        read_tier_tools=read.offered,
        readers=RepositoryReaders(
            search=read.search_repository,
            search_by_meaning=read.search_repository_by_meaning,
            index_notice=read.get_repository_index_freshness,
            list_files=read.list_repository_files,
            contains=read.branch_contains_revision,
            read_file=read.read_repository_file,
            code_outside=read.get_code_outside_the_patch
        ),
        branch_head=read.get_branch_head,
        write_branch=write.commit_to_new_branch,
        open_pull_request=write.open_pull_request,
        recorder=recorder,
        judge=judge
    )
