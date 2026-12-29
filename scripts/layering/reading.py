"""What a source file says, as the rules ask it: the names in it, where each is
from, and the types it declares.
"""
import ast
from collections.abc import Iterable, Iterator, Mapping

# The one annotation whose arguments are not all types: the first is, and what
# follows it is metadata - often a call, which builds something.
ANNOTATED = "Annotated"

# What an enum is declared on, by the name its base is spelled with.
ENUM_BASES = frozenset({"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag"})

# What a type annotation names a set of strings with, and what a module-level
# name is declared a type alias with.
LITERAL = "Literal"
TYPE_ALIAS = "TypeAlias"

# What a package's own module is called, which a front door's import names by
# the package alone.
INIT = "__init__"


def the_dotted_name_of(node: ast.expr) -> str | None:
    """`a.b.c` for the expression `a.b.c`, and `None` for anything that is not a
    plain chain of names."""
    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        within = the_dotted_name_of(node.value)

        return f"{within}.{node.attr}" if within is not None else None

    return None


def the_prose_in(tree: ast.AST) -> set[int]:
    """The string constants that are prose rather than code: a docstring, or
    any string standing alone as a statement - said to a reader, and passed to
    nothing."""
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }


def the_names_in(node: ast.AST) -> list[str]:
    """What `node` names, where it names anything: a definition, an argument,
    a name or an attribute read or bound, a keyword passed, a module imported
    and what is imported from it."""
    match node:
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return [name]
        case ast.Name(id=name) | ast.Attribute(attr=name) | ast.arg(arg=name):
            return [name]
        case ast.keyword(arg=str(name)):
            return [name]
        case ast.alias(name=name, asname=asname):
            return [name] if asname is None else [name, asname]
        case ast.ImportFrom(module=str(module)):
            return [module]
        case _:
            return []


def the_names_stored_in(target: ast.expr) -> set[str]:
    """Every name an assignment's target binds: itself, or those it unpacks to."""
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def _the_literal_strings_in(annotation: ast.expr) -> list[str]:
    """The strings each `Literal` in `annotation` names, through `X | None`,
    `Optional` and the type an `Annotated` carries."""
    return [
        element.value
        for node in _the_types_in(annotation)
        if isinstance(node, ast.Subscript) and the_name_referred_to(node.value) == LITERAL
        for element in (node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice])
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    ]


def _the_names_a_class_declares(declared: ast.ClassDef) -> list[str]:
    """What a class declares at its top: each field's name and the strings of a
    `Literal` it is typed as, and for an enum each member's name and its value
    where the value is a string."""
    is_an_enum = any(
        (base.id if isinstance(base, ast.Name) else base.attr
         if isinstance(base, ast.Attribute) else None) in ENUM_BASES
        for base in declared.bases
    )
    names: list[str] = []

    for statement in declared.body:
        match statement:
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation):
                names.extend([name, *_the_literal_strings_in(annotation)])
            case ast.Assign(targets=[ast.Name(id=name)], value=value) if is_an_enum:
                names.append(name)

                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    names.append(value.value)

    return names


def the_types_declared_in(tree: ast.Module) -> dict[str, tuple[int, list[str]]]:
    """Each type a module declares at its top, by its name, with its line and its
    names: a class's, and a type alias's - `type X = ...`, `X: TypeAlias = ...`
    or `X = Literal[...]` - which are the strings of the `Literal` it stands for."""
    declared: dict[str, tuple[int, list[str]]] = {}

    for statement in tree.body:
        match statement:
            case ast.ClassDef(name=name, lineno=line):
                declared[name] = (line, _the_names_a_class_declares(statement))
            case ast.TypeAlias(name=ast.Name(id=name), value=value, lineno=line):
                declared[name] = (line, _the_literal_strings_in(value))
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation,
                               value=ast.expr() as value, lineno=line) if (
                    the_name_referred_to(annotation) == TYPE_ALIAS):
                declared[name] = (line, _the_literal_strings_in(value))
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Subscript() as value,
                            lineno=line) if the_name_referred_to(value.value) == LITERAL:
                declared[name] = (line, _the_literal_strings_in(value))

    return declared


def the_module_at(name: str, trees: Mapping[str, ast.Module]) -> str | None:
    """The module `name` imports, as `trees` holds it: itself, or its package's
    `__init__` - or `None` where it is no module of the workspace."""
    return next((module for module in (name, f"{name}.{INIT}") if module in trees), None)


def the_module_imported_by(node: ast.ImportFrom, importer: str) -> str:
    """The dotted name `node` imports from, its dots resolved against `importer`."""
    if not node.level:
        return node.module or ""

    package = (importer.removesuffix(f".{INIT}") if importer.endswith(f".{INIT}")
               else importer.rpartition(".")[0]).split(".")
    base = package[:len(package) - node.level + 1]

    return ".".join([*base, *([node.module] if node.module else [])])


def where_declared(name: str, offered_by: str, trees: Mapping[str, ast.Module],
                   seen: frozenset[str] = frozenset()) -> str | None:
    """The module that declares the type `name`, starting from the module
    offering it - itself, or the module it imported `name` from, followed to
    where it is declared - or `None` where `name` is no type of the workspace."""
    if offered_by in seen:
        return None

    tree = trees[offered_by]

    if name in the_types_declared_in(tree):
        return offered_by

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    source = the_module_at(the_module_imported_by(node, offered_by), trees)

                    return (None if source is None
                            else where_declared(alias.name, source, trees, seen | {offered_by}))

    return None


def the_classes_built_on(trees: Iterable[ast.AST], base: str) -> set[str]:
    """Every class these modules declare on `base`, by name - directly, or on
    another such class, however many classes down, whether a base is named
    bare, through its module or under another name it was imported as."""
    bases_of: dict[str, set[str]] = {}

    for tree in trees:
        imported_as = the_names_imported_as(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases_of.setdefault(node.name, set()).update(
                    imported_as.get(name, name) for base in node.bases
                    if (name := the_name_referred_to(base)) is not None
                )

    found = {base}
    grown = True

    while grown:
        grown = False

        for name, bases in bases_of.items():
            if name not in found and bases & found:
                found.add(name)
                grown = True

    return found - {base}


def the_trees_of(sources: Mapping[str, str]) -> dict[str, ast.AST]:
    """Each module's syntax tree, by its dotted name - but a module that does
    not parse, which is not this guard's complaint: ruff and mypy both say so
    first."""
    trees: dict[str, ast.AST] = {}

    for module, source in sources.items():
        try:
            trees[module] = ast.parse(source)
        except SyntaxError:
            continue

    return trees


def the_names_imported_as(tree: ast.AST) -> dict[str, str]:
    """Each name a module imported something under another name as, and what
    it imported: `Chat` for `from chat_platform.slack import SlackSettings as
    Chat`."""
    return {
        alias.asname: alias.name.rpartition(".")[2]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
        if alias.asname is not None
    }


def the_type_positions_in(tree: ast.AST) -> set[int]:
    """Every node standing where a type is named - an annotation's types, a
    class's bases, a type parameter's bound, constraints or default, and what a
    type alias stands for - which says what something is and reads nothing. A
    call is
    never a type position, wherever it sits: `Field(default_factory=...)` or
    `Depends(...)` inside an `Annotated` builds, and the metadata `Annotated`
    carries after its type is not a type either."""
    saying: list[ast.expr] = []

    for node in ast.walk(tree):
        match node:
            case ast.arg(annotation=ast.expr() as annotation):
                saying.append(annotation)
            case ast.FunctionDef(returns=ast.expr() as returns) | ast.AsyncFunctionDef(
                    returns=ast.expr() as returns):
                saying.append(returns)
            case ast.AnnAssign(annotation=annotation):
                saying.append(annotation)
            case ast.ClassDef(bases=bases):
                saying.extend(bases)
            case ast.TypeVar(bound=ast.expr() as bound):
                # `[S: A]` bounds `S` by `A`, and `[S: (A, B)]` constrains it to
                # either: the tuple is the constraints' spelling, not a value.
                saying.extend(bound.elts if isinstance(bound, ast.Tuple) else [bound])
            case ast.TypeAlias(value=value):
                saying.append(value)
            case _:
                pass

        # `[S = A]` defaults `S` to `A`, as `[*Ts = ...]` and `[**P = ...]` do theirs.
        match node:
            case ast.TypeVar(default_value=ast.expr() as default) | ast.ParamSpec(
                    default_value=ast.expr() as default) | ast.TypeVarTuple(
                    default_value=ast.expr() as default):
                saying.append(default)
            case _:
                pass

    return {id(inner) for outer in saying for inner in _the_types_in(outer)}


def _the_types_in(annotation: ast.expr) -> Iterator[ast.expr]:
    """The nodes of `annotation` that name a type, stopping at a call, and
    reading only the first argument of an `Annotated`."""
    match annotation:
        case ast.Call():
            return
        case ast.Subscript(value=value, slice=ast.Tuple(elts=[first, *_])) if (
                the_name_referred_to(value) == ANNOTATED):
            yield annotation
            yield from _the_types_in(value)
            yield from _the_types_in(first)
        case _:
            yield annotation

            for child in ast.iter_child_nodes(annotation):
                if isinstance(child, ast.expr):
                    yield from _the_types_in(child)


def the_name_referred_to(node: ast.expr) -> str | None:
    """The name an expression refers to something by - `Settings` in `Settings`
    and in `config.Settings` - or `None` where it is not a name."""
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case _:
            return None


def where_each_name_is_from(tree: ast.AST) -> dict[str, str]:
    """What each name a module imports stands for, as its dotted name: `core.RunLost`
    for `from core import RunLost`, whatever name it was given."""
    return {
        alias.asname or alias.name: (f"{node.module}.{alias.name}"
                                     if isinstance(node, ast.ImportFrom) else alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
        if isinstance(node, ast.ImportFrom) or alias.asname is not None
    }
