"""What one deploy's diff did to a setting or to a function: whether it moved the one
from one value to another, or changed either at all.

Read off the lines of the patch. A setting is in the form a values file is written
in: a key and its value, flat or nested. A function or a class is the lines set in
under the line that defines it. Comments say nothing of either. Which deploy that
makes the one to blame is `carrying`'s.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Final, NamedTuple

from evidence_contract import HUNK_HEADER, FileRead

__all__ = ["it_carries"]

# How a line of a configuration file says it is a comment: YAML's, TOML's and
# INI's `#`, INI's `;`, and the `//` of JSON with comments.
_COMMENT_MARKS: Final = ("#", ";", "//")
# A comment, from its mark to the end of the line: the whole line, or what
# follows the code after a space.
_A_COMMENT: Final = re.compile(
    rf"(?:^|\s)(?:{'|'.join(re.escape(mark) for mark in _COMMENT_MARKS)}).*$")


def it_carries(files: Sequence[FileRead], path: str | None, key: str,
               from_state: str | None, to_state: str | None) -> bool:
    """Whether a deploy's diff, as the read tier read it, carries the setting
    `key` - in the file `path` where one is named - from `from_state` to
    `to_state`, or changes it at all where no states are named.

    A file named alone carries what it blames wherever the diff names it, on
    either side, its patch shown or not: the name is what says the deploy
    touched it.

    Two states in words (`_said_in_words`) name nothing a diff could spell, so
    with a file named they are asked as no states are."""
    if path is None:
        return (from_state is not None and to_state is not None
                and _it_moves(_the_hunks_of(files), key, from_state, to_state))

    named = [changed for changed in files if changed.path == path]
    hunks = _the_hunks_of(named)
    changed_at_all = _it_changes(hunks, key) if key else bool(named)
    if from_state is None or to_state is None:
        return changed_at_all

    moved = (_it_moves(hunks, key, from_state, to_state) if key
             else _one_key_moves(hunks, from_state, to_state))
    return moved or (changed_at_all
                     and _said_in_words(from_state) and _said_in_words(to_state))


class _Hunk(NamedTuple):
    """One hunk of a diff: its patch lines, and the line git names in its header
    as the section open where it begins - spelled as a patch line that changed
    nothing is, a space before the file's own text, and empty where the header
    names none."""

    lines: list[str]
    section: str


def _the_hunks_of(files: Sequence[FileRead]) -> list[_Hunk]:
    """Every hunk of every one of `files`, in order."""
    return [_Hunk(lines, section) for changed in files
            for lines, section in zip(changed.hunks, _the_sections_of(changed), strict=True)]


def _the_sections_of(changed: FileRead) -> list[str]:
    """What follows the second `@@` of each hunk's header, a hunk each and in
    their order. Lines before the first header are a hunk with none."""
    patch = changed.patch or []
    headers = [line for line in patch if line.startswith(HUNK_HEADER)]
    if patch and not patch[0].startswith(HUNK_HEADER):
        headers.insert(0, "")

    return ["".join(header.split(HUNK_HEADER, 2)[2:]) for header in headers]


def _said_in_words(state: str) -> bool:
    """Whether a state is a description and no value: two words or more, and no
    figure in any. "month total kept" is; "6379", "kept" and "30 seconds" could
    each be what a setting was set to, which a diff can be asked."""
    return len(state.split()) > 1 and not any(character.isdigit() for character in state)


def _it_changes(hunks: list[_Hunk], subject: str) -> bool:
    """Whether a deploy's diff changes what `subject` names, whatever it went
    between: the setting of that name, or the function or class of it."""
    return (_it_changes_the_setting(hunks, subject)
            or any(_it_changes_inside(hunk, subject.split(".")[-1]) for hunk in hunks))


def _it_changes_the_setting(hunks: list[_Hunk], subject: str) -> bool:
    """Whether a deploy's diff, as the read tier read it, removes or adds a
    line that sets the setting `subject` itself (`_it_sets_a_key`) - by its last
    part or the whole of it, by `_it_is_the_setting` - whatever states it went
    between.

    With no state to look for beside the name, a line that only mentions it - an
    import, a call, a type - is a change to something else."""
    *parents, last = subject.split(".")

    return any(line.startswith(("-", "+"))
               and (_it_sets_a_key(line, last) or _it_sets_a_key(line, subject))
               and _it_is_the_setting(hunk, at, subject, parents)
               for hunk in hunks
               for at, line in enumerate(hunk.lines))


def _it_sets_a_key(patch_line: str, key: str) -> bool:
    """Whether a patch line sets `key`: the name stands first on it, before a `:` or
    a `=`, or is the whole value of a `name:`, as an environment variable's is in a
    Kubernetes manifest."""
    code = _code_of(patch_line)
    name = rf"[\"']?{re.escape(key)}[\"']?"

    return (re.match(rf"{_BEFORE_A_KEY}{name}\s*(?::(?!:)|=(?!=))", code) is not None
            or re.match(rf"{_BEFORE_A_KEY}[\"']?name[\"']?\s*:\s*{name}\s*,?\s*$", code)
            is not None)


# What can stand before the key a line sets: a list's dash, and the words a shell
# and JavaScript declare a name with.
_BEFORE_A_KEY: Final = r"\s*(?:-\s+)?(?:(?:export|const|let|var)\s+)*"


def _it_changes_inside(hunk: _Hunk, name: str) -> bool:
    """Whether `hunk` removes or adds a line of the function or class `name`: the
    line that opens it, or one set in under that.

    A line taken away is placed in the file as it was, and one added in the file
    as it became, so each is read among the lines of its own side alone."""
    return any(line.startswith(marker) and _it_names_something(line)
               and _it_lies_in(name, side, at, hunk.section)
               for marker in ("-", "+")
               for side in [[line for line in hunk.lines if line.startswith((marker, " "))]]
               for at, line in enumerate(side))


def _it_lies_in(name: str, side: list[str], at: int, section: str) -> bool:
    """Whether the line at `at` of one side of a hunk is in the definition of
    `name`: is the line that opens it, or has it among what it is set in under.

    What a line is set in under is found walking up by strictly smaller indents:
    the nearest line above set in less far, then the nearest above that set in
    less far again. A second line as far in as one already reached is another
    definition's, ended before this one began. A blank line, a comment and a line
    that closes a bracket are walked past: the last is part of what it closes,
    and a signature written over several lines closes at the margin of its `def`.

    The section the hunk's header names stands in for the lines above the hunk,
    where the walk leaves off still set in further than the section is."""
    if _it_opens(side[at], name):
        return True

    # A line that closes a bracket is set in as far as what opened it.
    indent = _indent_of(side[at]) + (1 if _it_closes_a_bracket(side[at]) else 0)
    for line in reversed(side[:at]):
        if (not _it_names_something(line) or _it_closes_a_bracket(line)
                or _indent_of(line) >= indent):
            continue
        if _it_opens(line, name):
            return True
        indent = _indent_of(line)

    return _indent_of(section) < indent and _it_opens(section, name)


def _it_closes_a_bracket(patch_line: str) -> bool:
    """Whether a patch line's own text starts by closing a bracket."""
    return _own_text(patch_line).lstrip().startswith((")", "]", "}"))


def _it_opens(patch_line: str, name: str) -> bool:
    """Whether a patch line opens the definition of `name`: a word that defines,
    then the name whole, and then what it takes or holds. The word is what tells a
    definition from a call that opens a block, `if record_purchase(x):`; between
    the two a method can name what it is a method of, `func (l *Ledger) add(`."""
    return re.search(
        rf"(?<!\w){_A_WORD_THAT_DEFINES}\s+(?:\([^()]*\)\s*)?{re.escape(name)}"
        rf"(?=\s*(?:[(:\[<{{]|extends\b|$))", _code_of(patch_line)) is not None


# What a line that defines a function or a class says before its name. A language
# that says none of these has no definition found in it.
_A_WORD_THAT_DEFINES: Final = "(?:def|class|function|func|fn)"


def _it_moves(hunks: list[_Hunk], subject: str, from_state: str, to_state: str) -> bool:
    """Whether a deploy's diff, as the read tier read it, moves the setting
    `subject` from `from_state` to `to_state`.

    Within one hunk: a removed line naming the setting - its last part or the
    whole of it - and the state it left, and an added line naming it and the
    state it went to - each the setting's own line, by `_it_is_the_setting`.

    A setting the investigation named in its own words - "metrics port name"
    - is named by no line, and there the value is what the diff spells: one
    key, under one parent, losing the state the setting left and gaining the
    one it went to, each the whole value - the key and the key it sits under
    sharing two words with the setting's name, or every word of a name of
    one. The two states alone would credit any key moving that way - one to
    two, v1 to v2 - and one word, a "version" or a "name", any key of that
    kind.
    """
    return any((_it_sets(hunk, "-", subject, from_state)
                and _it_sets(hunk, "+", subject, to_state))
               or (not _it_names_the_setting(hunk.lines, subject)
                   and _a_key_like_it_moves(hunk.lines, subject, from_state, to_state))
               for hunk in hunks)


def _it_names_the_setting(hunk: list[str], subject: str) -> bool:
    """Whether any line of `hunk` names the setting - its last part or the
    whole of it."""
    last = subject.split(".")[-1]
    return any(_names(_code_of(line), last) or _names(_code_of(line), subject)
               for line in hunk)


def _a_key_like_it_moves(hunk: list[str], subject: str, from_state: str, to_state: str) -> bool:
    """Whether one key in `hunk` goes from `from_state` to `to_state` - removed
    at the one and added at the other under the same parent, each the key's
    whole value - where the key and the nearest key it sits under share with
    `subject` two of its words, or all of a one-word name."""
    words = _the_words_of(subject)
    needed = min(2, len(words))

    return any(len(words & _the_words_of(key, parent)) >= needed
               for key, parent in _the_keys_moved(hunk, from_state, to_state))


def _one_key_moves(hunks: list[_Hunk], from_state: str, to_state: str) -> bool:
    """Whether exactly one key, across a diff's hunks, goes from `from_state`
    to `to_state` (`_the_keys_moved`) - two, and the diff cannot say which a
    file named alone meant."""
    return len({moved for hunk in hunks
                for moved in _the_keys_moved(hunk.lines, from_state, to_state)}) == 1


def _the_keys_moved(hunk: list[str], from_state: str, to_state: str) -> set[tuple[str, str]]:
    """Each key in `hunk`, with the key it sits under, removed at `from_state`
    and added at `to_state` under the same parent, each the key's whole value."""
    keyed = _the_keyed_lines(hunk)
    left = {(key, parent) for marker, key, value, parent in keyed
            if marker == "-" and value == from_state}

    return {(key, parent) for marker, key, value, parent in keyed
            if marker == "+" and value == to_state and (key, parent) in left}


def _the_keyed_lines(hunk: list[str]) -> list[tuple[str, str, str, str]]:
    """Each line of `hunk` setting a key to a value: its marker, the key, the
    value without quotes, and the key it sits under - the nearest line above
    set in less far that names something, or nothing."""
    keyed = []
    for at, line in enumerate(hunk):
        found = _A_KEYED_LINE.match(_code_of(line))
        if found is None:
            continue
        indent = _indent_of(line)
        above = next((hunk[place] for place in range(at - 1, -1, -1)
                      if _it_names_something(hunk[place]) and _indent_of(hunk[place]) < indent),
                     None)
        parent = _A_KEYED_LINE.match(_code_of(above)) if above is not None else None
        keyed.append((line[:1], found["key"], found["value"].strip("'\""),
                      parent["key"] if parent is not None else ""))
    return keyed


# A line setting a key, flat or nested: `key: value` or `key = value`, the
# value possibly empty where the key opens a block.
_A_KEYED_LINE: Final = re.compile(r"^\s*(?P<key>[\w.-]+)\s*[:=]\s*(?P<value>.*?)\s*$")


def _the_words_of(*names: str) -> set[str]:
    """The words names are made of, lower-cased: split at dots, dashes,
    underscores, spaces and each capital starting a word, as `portName` is
    port and name."""
    return {word.lower() for name in names
            for part in re.split(r"[\s._-]+", name)
            for word in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", part)}


def _it_sets(hunk: _Hunk, marker: str, subject: str, state: str) -> bool:
    """Whether a line of `hunk` that the diff marks with `marker` - removed or
    added - is the setting `subject` at `state`: naming its last part, as a
    nested key does, or the whole of it, as a flat one does."""
    *parents, last = subject.split(".")

    return any(line.startswith(marker)
               and (_names(_code_of(line), last) or _names(_code_of(line), subject))
               and _names(_code_of(line), state)
               and _it_is_the_setting(hunk, at, subject, parents)
               for at, line in enumerate(hunk.lines))


def _it_is_the_setting(hunk: _Hunk, at: int, subject: str, parents: list[str]) -> bool:
    """Whether the line at `at` is the setting `subject` itself, and not another
    of the same last name: it names the whole of it, as a flat `a.b = v` does,
    or - walking up from it - each nearest line set in less far names the next
    of its parents in turn, as a nested `a:` over `  b: v` does. A blank line
    and a comment name nothing, and are walked past.

    A setting far down its section is shown without the line that opens it.
    So where no line of the hunk is set in less far, the section its header
    names stands in - for the outermost parent alone: git names the nearest
    line it takes for a section's, and says nothing of a level between."""
    lines, section = hunk
    if _names(_code_of(lines[at]), subject):
        return True

    indent = _indent_of(lines[at])
    for depth, parent in reversed(list(enumerate(parents))):
        above = next((place for place in range(at - 1, -1, -1)
                      if _it_names_something(lines[place]) and _indent_of(lines[place]) < indent),
                     None)
        if above is None:
            return (depth == 0 and _indent_of(section) < indent
                    and _names(_code_of(section), parent))
        if not _names(_code_of(lines[above]), parent):
            return False
        at, indent = above, _indent_of(lines[above])

    return True


def _it_names_something(patch_line: str) -> bool:
    """Whether a patch line's own text is a line of the file that names a key -
    not blank, and not a comment."""
    return bool(_code_of(patch_line).strip())


def _indent_of(patch_line: str) -> int:
    """How far a patch line's own text is set in, its marker aside."""
    text = _own_text(patch_line)
    return len(text) - len(text.lstrip())


def _own_text(patch_line: str) -> str:
    """A patch line as the file has it, without the marker git puts before it -
    which a removed flat key's `-` would otherwise make part of its name."""
    return patch_line[1:]


def _code_of(patch_line: str) -> str:
    """A patch line's own text with its comment cut off - nothing left of a
    line that is one, and the code alone of a line that ends in one. What a
    comment spells is never a setting, a state or the key above one."""
    return _A_COMMENT.sub("", _own_text(patch_line))


def _names(line: str, word: str) -> bool:
    """Whether `word` is in `line` whole, not as part of a longer name."""
    return re.search(rf"(?<![\w.-]){re.escape(word)}(?![\w.-])", line) is not None
