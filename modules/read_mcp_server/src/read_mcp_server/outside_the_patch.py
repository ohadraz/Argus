"""What the code outside a patch does with what the patch changes, and what the files
it replaces no longer hold, as the read tier answers it.

Code-Fix said of code it did not change that every reader of a stored figure
trusts it, and one of those readers compares the figure with the purchases to
catch it being wrong. Each piece was read right on its own; the sentence about
them together was not. What each line outside the patch does with what the
patch changes is a fact the code holds, so the code says it, and the model is
not asked to.

How a file is read is its language's to say (`code_reading`), and which language
is the file's. What is decided here is what is asked of which file: a use in every
file the patch leaves alone, and a loss in every file it replaces. A replaced file
no language reads, or whose text its language cannot, is named instead: passed
over in silence, it would read as one that lost nothing.
"""

from __future__ import annotations

from collections.abc import Mapping

from code_reading import Language, Use, the_language_of
from fix_contract import CodeOutsideThePatch, CodeUse
from target_repository import SuiteNaming


def code_outside_the_patch(source: Mapping[str, str],
                           patch: Mapping[str, str],
                           suite_naming: SuiteNaming) -> CodeOutsideThePatch:
    """Every use, in the files `patch` does not touch, of what it changes in
    the files of `source` it replaces - every function and class those
    untouched files define, with each file defining it, what each replaced
    file no longer holds, and which of them could not be compared.
    `suite_naming` says which of the patch's files are tests, whose keywords write no
    field and whose tests are counted rather than named."""
    gone, unread = _what_is_gone(source, patch, suite_naming)

    return CodeOutsideThePatch(
        uses=sorted(_the_uses(source, patch, suite_naming), key=lambda use: (use.path, use.line)),
        defined=_what_is_defined_outside(source, patch),
        gone=gone,
        unread=unread
    )


def _the_uses(source: Mapping[str, str],
              patch: Mapping[str, str],
              suite_naming: SuiteNaming) -> list[CodeUse]:
    """What each language says of its own files: one language's code is no reader of
    what another's patch changes."""
    languages = {language for path in patch if (language := the_language_of(path)) is not None}

    return [_as_the_contract_says(use)
            for language in languages
            for use in language.uses_outside(_written_in(language, source),
                                             _written_in(language, patch),
                                             suite_naming.is_a_test_file)]


def _written_in(language: Language, files: Mapping[str, str]) -> dict[str, str]:
    return {path: text for path, text in files.items() if the_language_of(path) == language}


def _as_the_contract_says(use: Use) -> CodeUse:
    return CodeUse(name=use.name, path=use.path, line=use.line, function=use.function,
                   does=use.does, set_against_a_call=use.set_against_a_call)


def _what_is_defined_outside(source: Mapping[str, str],
                             patch: Mapping[str, str]) -> dict[str, list[str]]:
    """Each function and class the files `patch` does not touch define, with every
    file defining it, in the order of their paths."""
    defined: dict[str, list[str]] = {}

    for path, text in sorted(source.items()):
        language = the_language_of(path)

        if path in patch or language is None:
            continue

        for name in language.definitions.named_in(text) or []:
            defined.setdefault(name, []).append(path)

    return defined


def _what_is_gone(source: Mapping[str, str],
                  patch: Mapping[str, str],
                  suite_naming: SuiteNaming) -> tuple[dict[str, list[str]], list[str]]:
    """What each file `patch` replaces no longer holds, by path, and the replaced
    files nobody could compare, each in the patch's order. A file that lost nothing
    is in neither, and nor is one the patch adds, or that held nothing: it has
    nothing to lose."""
    gone: dict[str, list[str]] = {}
    unread: list[str] = []

    for path, text in patch.items():
        held = source.get(path)

        if not held:
            continue

        language = the_language_of(path)
        lost = None if language is None else language.what_it_lost(
            path, held=held, sent=text, is_a_test=suite_naming.is_a_test_file(path)
        )

        if lost is None:
            unread.append(path)
        elif lost:
            gone[path] = lost

    return gone, unread
