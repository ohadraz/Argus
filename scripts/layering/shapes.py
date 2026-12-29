"""That no port declares its vendor's shape under neutral names."""
import ast
import sys
from collections.abc import Collection, Iterator, Mapping
from typing import Any

from scripts.layering.lists import ARGUS_S_OWN_ON_THE_WIRE, SHAPED_LIKE_ITS_VENDOR
from scripts.layering.reading import (
    the_dotted_name_of,
    the_module_at,
    the_module_imported_by,
    the_names_stored_in,
    the_prose_in,
    the_types_declared_in,
    where_declared,
)
from scripts.layering.vendors import WORD, whose_adapter
from scripts.layering.workspace import PORT, REPOSITORY, is_within, the_shipped_modules

# How many of a type's names its own adapter has to say on its vendor's wire for
# the type to be the vendor's shape: one name in common is shared vocabulary.
A_SHAPE = 2

# What a module binds its logger with: a logging call's message and its `extra`
# stay in the process, and reach no vendor.
GET_LOGGER = frozenset({"logging.getLogger", "getLogger"})
LOGGER = frozenset({"logging.Logger", "Logger"})

# What opens a scope of its own, whose names the scope around it does not see.
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

# The keyword a logging call is handed its structured fields under, whose keys
# are the log's and nobody else's.
EXTRA = "extra"


def _the_words_of(text: str) -> tuple[str, ...]:
    """`text` as the words `VENDORS` reads, lower-cased: `deployedAt`,
    `deployed_at` and `"deployed-at"` are each `deployed at`."""
    return tuple(word.lower() for word in WORD.findall(text))


def _the_nodes_of_scope(scope: ast.AST) -> Iterator[ast.AST]:
    """Every node `scope` evaluates itself: its body, not that of a function,
    lambda or class defined in it - which is yielded, as a name it binds, and
    not entered."""
    match scope:
        case ast.FunctionDef(body=body) | ast.AsyncFunctionDef(body=body) | ast.ClassDef(
                body=body) | ast.Module(body=body):
            pending: list[ast.AST] = list(body)
        case ast.Lambda(body=body):
            pending = [body]
        case _:
            pending = []

    while pending:
        node = pending.pop()
        yield node

        if not isinstance(node, SCOPES):
            pending.extend(ast.iter_child_nodes(node))


def _is_a_logger_made(value: ast.expr | None) -> bool:
    """Whether `value` is `logging.getLogger(...)`."""
    return isinstance(value, ast.Call) and the_dotted_name_of(value.func) in GET_LOGGER


def _the_loggers_of_scope(scope: ast.AST, inherited: frozenset[str]) -> frozenset[str]:
    """The names that are loggers inside `scope`: one its own parameter declares
    a `Logger` or its own binding makes `logging.getLogger(...)`, and one it
    inherits from an enclosing scope - the module's among them - and does not
    bind to anything else. A name bound both ways is no logger: which binding
    holds at a call is not read."""
    made: set[str] = set()
    otherwise: set[str] = set()

    if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        arguments = scope.args
        for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                         *([arguments.vararg] if arguments.vararg else []),
                         *([arguments.kwarg] if arguments.kwarg else [])]:
            is_a_logger = (argument.annotation is not None
                           and the_dotted_name_of(argument.annotation) in LOGGER)
            (made if is_a_logger else otherwise).add(argument.arg)

    for node in _the_nodes_of_scope(scope):
        match node:
            case ast.Assign(targets=targets, value=value):
                for target in targets:
                    (made if _is_a_logger_made(value) and isinstance(target, ast.Name)
                     else otherwise).update(the_names_stored_in(target))
            case ast.AnnAssign(target=target, value=ast.expr() as value):
                (made if _is_a_logger_made(value) and isinstance(target, ast.Name)
                 else otherwise).update(the_names_stored_in(target))
            case ast.AugAssign(target=target) | ast.NamedExpr(target=target) | ast.For(
                    target=target) | ast.AsyncFor(target=target) | ast.comprehension(
                    target=target) | ast.withitem(optional_vars=ast.expr() as target):
                otherwise.update(the_names_stored_in(target))
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(
                    name=name) | ast.ExceptHandler(name=str(name)) | ast.MatchAs(
                    name=str(name)) | ast.MatchStar(name=str(name)):
                otherwise.add(name)
            case ast.alias(name=imported, asname=asname):
                otherwise.add(asname or imported.partition(".")[0])
            case _:
                pass

    return frozenset((inherited | made) - otherwise)


def _the_logged_in(tree: ast.Module) -> set[int]:
    """What a call on a logger says to the process's own log alone: its
    message, the first argument, and the keys of its `extra`. Its other
    arguments and the values of `extra` are code, which may read the vendor's
    answer as they are handed over. A name is a logger where Python binds it to
    one: scope by scope, a class's names unseen by the functions inside it."""
    logged: set[int] = set()
    pending: list[tuple[ast.AST, frozenset[str]]] = [(tree, frozenset())]

    while pending:
        scope, inherited = pending.pop()
        loggers = _the_loggers_of_scope(scope, inherited)
        # What a function inside a class inherits skips the class's own names.
        passed_on = inherited if isinstance(scope, ast.ClassDef) else loggers

        for node in _the_nodes_of_scope(scope):
            if isinstance(node, SCOPES) and node is not scope:
                pending.append((node, passed_on))
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in loggers):
                logged.update(id(message) for message in node.args[:1])
                logged.update(
                    id(key)
                    for keyword in node.keywords
                    if keyword.arg == EXTRA and isinstance(keyword.value, ast.Dict)
                    for key in keyword.value.keys
                    if key is not None
                )

    return logged


def _the_strings_in(tree: ast.Module) -> Iterator[tuple[ast.expr, str]]:
    """Every string `tree` holds, with its text: a constant, and an f-string as
    one string - its literal parts joined, a space where each value stood -
    never part by part, since it is handed to code whole. A format spec is no
    string of its own."""
    f_strings = [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr)]
    specs = {id(value.format_spec)
             for node in f_strings for value in node.values
             if isinstance(value, ast.FormattedValue) and value.format_spec is not None}
    parts = {id(value) for node in f_strings for value in node.values}

    for f_string in f_strings:
        if id(f_string) not in specs:
            yield f_string, "".join(
                value.value if isinstance(value, ast.Constant) and isinstance(value.value, str)
                else " "
                for value in f_string.values
            )

    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in parts):
            yield node, node.value


def _what_goes_on_the_wire(source: str, own: Collection[str] = frozenset()
                           ) -> set[tuple[str, ...]]:
    """Every string `source` hands to code, as its words - prose left out, since
    a docstring explaining the vendor's keys puts none of them on its wire, and
    so are what it says only to its log, and the words `own` lists as Argus's."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()  # not this guard's complaint; ruff and mypy both say so first

    left_out = the_prose_in(tree) | _the_logged_in(tree)
    argus_s = {_the_words_of(word) for word in own}

    return {
        words
        for node, text in _the_strings_in(tree)
        if id(node) not in left_out
        and (words := _the_words_of(text))
        and words not in argus_s
    }


def _the_held_types(trees: Mapping[str, ast.Module]) -> dict[tuple[str, str], set[tuple[str, str]]]:
    """Each type held to a vendor's shape, by the module declaring it and its
    name, with each package and vendor whose wire there it is held to.

    A port's every type, to each vendor with an adapter in the port's package.
    And every type an adapter imports by name that a module of the workspace
    declares and no adapter does - followed through whatever re-exports it, a
    front door or a sibling adapter's module - to that adapter's vendors in the
    adapter's own package: what it builds or reads its vendor's answers into is
    what crosses out of it."""
    held: dict[tuple[str, str], set[tuple[str, str]]] = {}

    for port in _the_ports_in(trees):
        package = port.rpartition(".")[0]
        vendors = {vendor for module in trees if is_within(module, {package}) and module != port
                   for vendor in whose_adapter(module)}

        for type_name in the_types_declared_in(trees[port]):
            held.setdefault((port, type_name), set()).update(
                (package, vendor) for vendor in vendors)

    for adapter, tree in trees.items():
        vendors = whose_adapter(adapter)
        package = adapter.partition(".")[0]

        for node in ast.walk(tree) if vendors else ():
            if not isinstance(node, ast.ImportFrom):
                continue

            source = the_module_at(the_module_imported_by(node, adapter), trees)

            if source is None:
                continue

            for alias in node.names:
                declared_in = where_declared(alias.name, source, trees)

                if declared_in is not None and not whose_adapter(declared_in):
                    held.setdefault((declared_in, alias.name), set()).update(
                        (package, vendor) for vendor in vendors)

    return held


def _argus_s_words_in(module: str, own: Mapping[str, tuple[frozenset[str], str]]
                      ) -> set[str]:
    """The words `own` lists as Argus's in `module`: its own entry's, and that
    of any package of the adapter's it sits in."""
    return {word for listed, (words, _) in own.items() if is_within(module, {listed})
            for word in words}


def _the_names_matched(
    sources: Mapping[str, str],
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[tuple[str, int, str, str, dict[tuple[str, ...], str]]]:
    """Each held type in a vendor's shape, as the module declaring it, its line,
    its name, the vendor, and the names of it that vendor's wire says - by their
    words, each as the type first spells it: two or more of them is the shape."""
    trees: dict[str, ast.Module] = {}

    for module, source in sources.items():
        try:
            trees[module] = ast.parse(source)
        except SyntaxError:
            continue  # not this guard's complaint; ruff and mypy both say so first

    wires = {
        module: (vendors, _what_goes_on_the_wire(source, _argus_s_words_in(module, own)))
        for module, source in sources.items()
        if (vendors := whose_adapter(module))
    }

    shaped = []

    for (declared_in, type_name), held_to in sorted(_the_held_types(trees).items()):
        line, names = the_types_declared_in(trees[declared_in])[type_name]

        for package, vendor in sorted(held_to):
            wire = {words for module, (vendors, said) in wires.items()
                    if vendor in vendors and is_within(module, {package}) for words in said}
            matched: dict[tuple[str, ...], str] = {}

            for name in names:
                if (words := _the_words_of(name)) in wire:
                    matched.setdefault(words, name)

            if len(matched) >= A_SHAPE:
                shaped.append((declared_in, line, type_name, vendor, matched))

    return shaped


def _the_ports_in(sources: Mapping[str, Any]) -> list[str]:
    """Every port among `sources`, by its dotted name."""
    return sorted(module for module in sources if module.rpartition(".")[2] == PORT)


def the_port_types_shaped_like_their_vendor(
    sources: Mapping[str, str],
    justified: Mapping[str, Mapping[str, tuple[frozenset[str], str]]] = SHAPED_LIKE_ITS_VENDOR,
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[tuple[str, int, str, str, list[str]]]:
    """Every type held to its vendor's shape and in it, as the module declaring
    it, the line, the type, the vendor and the names of it that matched that
    `justified` does not cover.

    Held are a port's types - a port is a module named `port`, and its adapters
    the modules of its package named for a vendor - and every type an adapter
    imports by name that no adapter declares. A type is
    in a vendor's shape where two or more of its names - a field, the strings of
    a `Literal` it is typed as, an enum member's name or value, or the strings
    of the `Literal` an alias stands for - are a string an adapter of that
    vendor in its package hands to code: the vendor's keys and values, which is
    how its API arrives in a port carrying no vendor's name at all. What an
    adapter says only to its log is not handed to its vendor, nor are the words
    `own` lists as Argus's. One name in common is shared vocabulary, and passes.

    The wire is the strings an adapter says, so a vendor spoken through its
    SDK's typed calls - keyword names, attributes of its objects - is seen only
    as far as its strings: `vector_store_qdrant` speaks its wire almost wholly
    as keywords, and a clean report on `core.vector_store` proves little.

    Empty where no type carries its vendor's shape past what is covered.
    """
    reported = []

    for declared_in, line, type_name, vendor, matched in _the_names_matched(sources, own):
        covered = {_the_words_of(name)
                   for name in justified.get(declared_in, {}).get(type_name, (frozenset(), ""))[0]}

        if uncovered := sorted(name for words, name in matched.items() if words not in covered):
            reported.append((declared_in, line, type_name, vendor, uncovered))

    return reported


def the_stale_justifications(
    sources: Mapping[str, str],
    justified: Mapping[str, Mapping[str, tuple[frozenset[str], str]]] = SHAPED_LIKE_ITS_VENDOR,
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[str]:
    """Every name `justified` covers that no longer matches - its type out of its
    vendor's shape, the name gone from it or from the wire, or the type not
    there at all - as `module.Type: name`: a reason outliving what it covers,
    which would let the shape back in with nobody deciding it should."""
    matched: dict[tuple[str, str], set[tuple[str, ...]]] = {}

    for declared_in, _, type_name, _, names in _the_names_matched(sources, own):
        matched.setdefault((declared_in, type_name), set()).update(names)

    return sorted(
        f"{declared_in}.{type_name}: {name}"
        for declared_in, types in justified.items()
        for type_name, (names, _) in types.items()
        for name in names
        if _the_words_of(name) not in matched.get((declared_in, type_name), set())
    )


def the_stale_own_words(
    sources: Mapping[str, str],
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[str]:
    """Every word `own` lists as Argus's that no module of its adapter - the
    module it names, or the modules of the package it names - hands to code any
    more, or whose adapter is not there, as `adapter: word`: an allowance
    outliving its word, which would let the vendor's own back in unseen."""
    said: dict[str, set[tuple[str, ...]]] = {
        listed: {words for module, source in sources.items() if is_within(module, {listed})
                 for words in _what_goes_on_the_wire(source)}
        for listed in own
    }

    return sorted(
        f"{listed}: {word}"
        for listed, (words, _) in own.items()
        for word in words
        if _the_words_of(word) not in said[listed]
    )


def no_port_carries_its_vendor_s_shape() -> None:
    """Refuses a type held to its vendor's shape and in it past what a reason
    covers, a reason covering what no longer matches, and a word listed as
    Argus's that its adapter no longer says."""
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    shaped = the_port_types_shaped_like_their_vendor(sources)
    stale = the_stale_justifications(sources)
    stale_own = the_stale_own_words(sources)

    if shaped:
        print(
            "these types are their vendor's shape:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> "
                f"{type_name} is {vendor}'s: {', '.join(names)}"
                for module, line, type_name, vendor, names in shaped
            )
            + "\nSay it in Argus's words, or list the type with the names and why in "
              "`SHAPED_LIKE_ITS_VENDOR` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if stale:
        print(
            "these reasons cover names that no longer match, or a type not there:\n"
            + "\n".join(f"  {justification}" for justification in stale)
            + "\nTake them out of `SHAPED_LIKE_ITS_VENDOR` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if stale_own:
        print(
            "these words listed as Argus's are no longer said by their adapter:\n"
            + "\n".join(f"  {word}" for word in stale_own)
            + "\nTake them out of `ARGUS_S_OWN_ON_THE_WIRE` in scripts/layering/lists.py.",
            file=sys.stderr
        )

    if shaped or stale or stale_own:
        sys.exit(1)
