"""Why a patch, or what is said of it, cannot be proposed as it was submitted - each reason in
the words it is sent back with, for the model to act on.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Final, NamedTuple

from code_reading import the_language_of
from fix_contract import CodeOutsideThePatch, CodeUse
from target_repository import SuiteNaming
from wording import said_as_a_list

from codefix_agent.prompting import (
    REPORT_TOOL_NAME,
    ProposedFile,
    SubmittedFix,
    brings_a_test,
    changes_only_configuration,
    the_paths_whose_content_is_a_placeholder,
    the_paths_whose_content_is_not_source,
)
from codefix_agent.repository_at import RepositoryAt

logger = logging.getLogger(__name__)

# What a submission that carried no files is told. The other ending is named
# rather than left to be remembered. Told only that files were missing, a model
# that had in fact found nothing to change would invent a change to satisfy the
# complaint, which is the worse of the two failures this is guarding - so the way
# to say that is put in front of it.
_NO_PATCH_WAS_ATTACHED: Final = (
    "That submission carried no files, so nothing was read from it. "
    "Submit again with the whole content of every file the fix touches. "
    "If what you meant is that the code needs no change, that is a "
    f"complete answer and {REPORT_TOOL_NAME} is how to give it."
)

# What a submission speaking of several pieces of code outside its patch at once
# is told, around the paragraph that does it and what that code does.
_SPOKEN_OF_TOGETHER: Final = (
    "That submission was not opened. A paragraph of its explanation speaks of "
    "several pieces of code outside your patch at once:"
)
_SAY_ONLY_YOUR_OWN: Final = (
    "Submit again with every line of code as it was, and the explanation and the "
    "comments in your files saying what the files your patch changes do - nothing "
    "of what code outside them does or does not do, beyond what the "
    "investigation's evidence names."
)

# The check each of these reasons is counted under, where it sends a submission back.
_NO_PATCH: Final = "no_patch"
_NOT_SOURCE: Final = "not_source"
_PLACEHOLDER: Final = "placeholder"
_NO_TEST: Final = "no_test"


class _Unfit(NamedTuple):
    """Why a patch, read on its own, is not one to propose: the check that found
    so, and what the submission is told."""

    check: str
    why: str


def why_it_cannot_be_proposed(files: Sequence[ProposedFile],
                              suite_naming: SuiteNaming) -> _Unfit | None:
    """What a submission is told where its patch, read on its own, is not one to
    propose - the first of what is wrong with it - or `None` where nothing is."""
    if not files:
        # A patch with nothing in it, which the submission's own schema
        # refuses and the client does not count (`what_does_not_fit`), so it
        # arrives from a provider that holds no model to `minItems`. The
        # model meant to attach a patch, and sent back it gets the turn to.
        #
        # Never read as a verdict, however often it arrives. The verdict is
        # a tool of its own, so a model that wanted it would have called
        # it, and reporting this as "there is nothing to change" would put
        # a conclusion in its mouth - which is what happened, on a live run
        # that submitted one naming the file and the bound it wanted. A
        # model that keeps sending this runs out instead, and running out
        # is what a reader is told.
        logger.warning("patch was empty")

        return _Unfit(_NO_PATCH, _NO_PATCH_WAS_ATTACHED)

    not_source = the_paths_whose_content_is_not_source(files)

    if not_source:
        # A patch that cannot be read as the language it is written in,
        # which is a submission to recover from rather than one to
        # propose. Sent back for the reason an empty one is: the model has
        # decided what to write and is one turn from writing it properly.
        logger.warning("patch is not source", extra={"paths": not_source})

        return _Unfit(_NOT_SOURCE, _that_is_not_source(not_source))

    placeholders = the_paths_whose_content_is_a_placeholder(files)

    if placeholders:
        # A file that parses and stands in for the one it names. Dropped, the
        # rest of the patch was proposed without the file the fix is in, so
        # it is sent back every time, as one that is not source is.
        logger.warning("patch holds a placeholder", extra={"paths": placeholders})

        return _Unfit(_PLACEHOLDER, _that_is_a_placeholder(placeholders))

    if not (brings_a_test(files, suite_naming)
            or changes_only_configuration(proposed.path for proposed in files)):
        # A patch to code that brings no test, which proves nothing however
        # sound it is. Sent back every time, as one that is not source is: a
        # model that keeps sending it runs out, and no pull request is
        # opened on a fix its postmortem would send a reader to test.
        logger.warning("patch brings no test")

        return _Unfit(_NO_TEST, _no_test_was_brought(suite_naming))

    return None


def _that_is_not_source(paths: list[str]) -> str:
    """What a submission is told where a file's content is not the language it is.

    The paths are named. What happened on the run this exists for is that the
    model wrote the whole module into its explanation and pointed `content` at
    it - so a complaint that did not say which file it means would be answered by
    a model re-reading its own prose for the answer it already has.

    Said as "not source" rather than as the parser's message. A `SyntaxError` from
    line one of `(see above)` describes the placeholder rather than the mistake,
    and the mistake is that a pointer was sent where a file belongs.
    """
    languages = dict.fromkeys(language.name for path in paths
                              if (language := the_language_of(path)) is not None)

    return (
        f"The content submitted for {', '.join(paths)} is not source - it "
        f"does not parse as {' or '.join(languages)}, so writing it out would replace the file "
        f"with something nothing can read. Submit again with that file's "
        f"whole new text as the value of its content, and nothing referring "
        f"to text written anywhere else."
    )


def _that_is_a_placeholder(paths: list[str]) -> str:
    """What a submission is told where a file's content stands in for the file -
    naming the paths, for the reasons one that is not source is."""
    return (
        f"The content submitted for {', '.join(paths)} is a placeholder and not "
        f"the file - written out, it would replace the whole file with it. "
        f"Submit again with that file's whole new text as the value of its "
        f"content, beside every other file the fix touches."
    )


def that_leaves_code_out(gone: Mapping[str, Sequence[str]]) -> str:
    """What a submission is told its files leave out, file by file: `gone`, what
    it was not told of before.

    Both readings are named, and what to do under each: told only that code is
    missing, a model that meant to remove it would put it back.
    """
    rows = "\n".join(f"  {path}: {', '.join(names)}" for path, names in gone.items())

    return (
        "That submission was not opened. Each file you send replaces the whole "
        f"file, and yours leave out code these files hold now:\n{rows}\n\n"
        "If you left it out by mistake, submit again with the whole content of "
        "every file the fix touches. If you meant to remove it, submit the same "
        "files again."
    )


def _no_test_was_brought(suite_naming: SuiteNaming) -> str:
    """What a submission is told where it changes code and none of its files is a
    test.

    The other ending is named, as the empty patch's is: told only that a test is
    missing, a model that had found nothing to change would invent a change to
    test.
    """
    return (
        "That submission changes code and brought no test, so it was not "
        "proposed. Submit again with the test that exposes the fault beside the "
        f"fix, in a file named {suite_naming.a_new_test_is_named}: it fails against "
        "the code as it stands and passes with your change. If what you meant is that "
        f"the code needs no change, that is a complete answer and {REPORT_TOOL_NAME} is "
        "how to give it."
    )


class _OutsideRead(NamedTuple):
    """How the code outside a patch uses what it changes, and every file the
    repository holds - what a sentence about that code is recognised by."""

    read: CodeOutsideThePatch
    listing: list[str]


def the_code_outside(submitted: SubmittedFix, read: RepositoryAt) -> _OutsideRead | None:
    """How the code outside a submission's patch uses what it changes, at the
    commit the patch was written against - `None` where the read tier could
    not say.

    Checked rather than blocked on: a source that could not be fetched is no
    reason to hold back a fix, nor is a replaced file nobody could compare. The
    warning says that the check was skipped, and the pull request says it to
    whoever approves the fix. The model is told neither: nothing it could send
    again would change it."""
    try:
        outside = _OutsideRead(
            read=read.code_outside(submitted.patch()),
            listing=read.paths()
        )
    except Exception:
        logger.warning("code outside the patch could not be read", exc_info=True)

        return None

    if outside.read.unread:
        logger.warning("files not compared with the ones they replace",
                       extra={"paths": outside.read.unread})

    return outside


def spoken_of_together(paragraph: str, outside: CodeOutsideThePatch) -> str:
    """What a submission is told where a paragraph speaks of several pieces of
    code outside its patch at once: the paragraph, with what that code does said
    by the code itself.

    Every file stays as it was - nothing is wrong with the patch - and what is
    asked again is the words: the explanation, and the comments in the files,
    where the same sentence was found living too.
    """
    names = list(dict.fromkeys(use.name for use in outside.uses))
    rows = "\n".join(a_row(use) for use in outside.uses)
    what_it_does = (
        f"How the code outside your patch uses {said_as_a_list(names)}, which your patch "
        f"changes, is published beside the explanation, said by Argus from the code "
        f"itself:\n{rows}\n\nSo the explanation does not say it. "
        if outside.uses else ""
    )

    return f"{_SPOKEN_OF_TOGETHER}\n\n{paragraph}\n\n{what_it_does}{_SAY_ONLY_YOUR_OWN}"


def a_row(use: CodeUse) -> str:
    """One line outside a patch, where it is and what it does - said the same
    way to the model and to whoever reads the pull request."""
    function = f", in {use.function}" if use.function else ""

    return f"  {use.path}:{use.line}{function}: {use.does}"
