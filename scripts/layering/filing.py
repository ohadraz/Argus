"""Who may file a call to a tool server in the replay log."""
import ast
from collections.abc import Mapping

from scripts.layering.lists import (
    A_CALL_TYPE,
    A_TOOL_CALL,
    A_TOOL_CALL_AS_STORED,
    WHAT_FILES_A_TOOL_CALL,
    WHO_FILES_A_TOOL_CALL,
    WHO_HANDS_IT_ON,
)
from scripts.layering.reading import the_dotted_name_of, the_module_imported_by
from scripts.layering.workspace import REPOSITORY, is_within, the_shipped_modules


def the_tool_calls_filed_outside_the_log(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place a module that may not could file a tool call, as the module and
    the line: where one other than `core.replay` names the type a call is filed as,
    and where one outside `WHO_HANDS_IT_ON` names `Receipts`, which files it.

    `sources` is each module's source, keyed by its dotted name. Naming the type is
    any spelling that comes to the member: `CallType.MCP` however the type was bound,
    `CallType["MCP"]`, and `CallType("mcp")`. One only compared with files nothing,
    as a reader of the log's rows does, and is left out.

    Empty where each tier's client alone files its calls.
    """
    return sorted(
        (module, lineno)
        for module, source in sources.items()
        for lineno in {
            *(() if is_within(module, [WHO_FILES_A_TOOL_CALL])
              else _the_tool_calls_named_in(source, module)),
            *(() if is_within(module, WHO_HANDS_IT_ON)
              else _the_places_naming_what_files_one(source, module))
        }
    )


def _the_places_naming_what_files_one(source: str, importer: str) -> list[int]:
    """The line of every place this source takes `Receipts` from the log, by name or
    through the log's module."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    log = WHO_FILES_A_TOOL_CALL.rpartition(".")[2]

    return [
        node.lineno
        for node in ast.walk(tree)
        if (isinstance(node, ast.ImportFrom)
            and the_module_imported_by(node, importer) == WHO_FILES_A_TOOL_CALL
            and any(alias.name == WHAT_FILES_A_TOOL_CALL for alias in node.names))
        or (isinstance(node, ast.Attribute) and node.attr == WHAT_FILES_A_TOOL_CALL
            and (the_dotted_name_of(node.value) or "").rpartition(".")[2] == log)
    ]


def _the_tool_calls_named_in(source: str, importer: str) -> list[int]:
    """The line of every place this source names the member. `importer` is the
    source's dotted name, against which a relative import is resolved."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    bound = {A_CALL_TYPE} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and the_module_imported_by(node, importer) == WHO_FILES_A_TOOL_CALL
        for alias in node.names
        if alias.name == A_CALL_TYPE and alias.asname is not None
    }

    only_compared = {each for node in ast.walk(tree) for each in _what_is_compared_in(node)}

    return sorted(node.lineno for node in ast.walk(tree)
                  if isinstance(node, ast.expr) and node not in only_compared
                  and _comes_to_a_tool_call(node, bound))


def _what_is_compared_in(node: ast.AST) -> list[ast.expr]:
    """What a node only compares with: a comparison's sides, those listed in one it
    looks among included, and what a `case` matches."""
    if isinstance(node, ast.MatchValue):
        return [node.value]

    if not isinstance(node, ast.Compare):
        return []

    sides = [node.left, *node.comparators]

    return [*sides, *(each for side in sides if isinstance(side, ast.Tuple | ast.Set | ast.List)
                      for each in side.elts)]


def _comes_to_a_tool_call(node: ast.expr, bound: set[str]) -> bool:
    """Whether this expression is the member, the type being named by one of
    `bound`, alone or on the module it is from."""
    match node:
        case ast.Attribute(value=of, attr=member) if member == A_TOOL_CALL:
            return _is_the_type(of, bound)
        case ast.Subscript(value=of, slice=ast.Constant(value=member)) if member == A_TOOL_CALL:
            return _is_the_type(of, bound)
        case ast.Call(func=of, args=[ast.Constant(value=stored)]) \
                if stored == A_TOOL_CALL_AS_STORED:
            return _is_the_type(of, bound)

    return False


def _is_the_type(of: ast.expr, bound: set[str]) -> bool:
    named = the_dotted_name_of(of)

    return named is not None and named.rpartition(".")[2] in bound


def only_the_log_files_a_tool_call() -> None:
    """Says each module that could file a tool call beside its tier's client, and
    refuses none."""
    modules = the_shipped_modules()
    named = the_tool_calls_filed_outside_the_log(
        {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    )

    if named:
        print(
            f"REPORTED, NOT REFUSED - these name `{A_CALL_TYPE}.{A_TOOL_CALL}` outside "
            f"`{WHO_FILES_A_TOOL_CALL}`, or `{WHAT_FILES_A_TOOL_CALL}` where nothing hands it "
            "to a client:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{lineno}"
                for module, lineno in named
            )
            + "\nThe client files each answered call through `Receipts`, once: a second row "
            "filed by whoever asked counts the call twice."
        )
    else:
        print("Only a tier's client files a call to a tool server.")
