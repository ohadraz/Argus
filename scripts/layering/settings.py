"""That each environment variable is declared by one settings class, under a name
the guard can work out.
"""
import ast
import sys
from collections.abc import Mapping

from scripts.layering.environment import (
    READS_ITS_FIELDS_FROM_THE_ENVIRONMENT,
    the_settings_classes_in,
)
from scripts.layering.reading import (
    ANNOTATED,
    the_dotted_name_of,
    the_module_at,
    the_module_imported_by,
    the_name_referred_to,
    the_trees_of,
    where_declared,
)
from scripts.layering.workspace import REPOSITORY, the_shipped_modules

# How pydantic-settings (2.15, `PydanticBaseEnvSettingsSource._extract_field_info`)
# is told the variables a field is read from. By the field's name behind its
# class's prefix, unless the field names variables of its own - its
# `validation_alias`, or else its `alias`: a string, each choice of an
# `AliasChoices` (an `AliasPath` among them by its first element), or every
# string of a lone `AliasPath` - which are read bare. `env_prefix_target` says
# which of the two the prefix goes in front of, and a field naming its own is
# read by its field's name as well where the class populates by name; an
# alias generator names whatever field names none. A class's configuration is
# its bases', the later base's over the earlier and `BaseSettings`' own saying
# no prefix, under its `model_config` - a call or a dict literal - under its
# class keywords. Private attributes, `ClassVar`s and the configuration itself
# are no field.
SETTINGS_CONFIGURATION = "model_config"
ENV_PREFIX = "env_prefix"
ENV_PREFIX_TARGET = "env_prefix_target"
BY_NAME = ("populate_by_name", "validate_by_name")
ALIAS_GENERATOR = "alias_generator"
NAMING_SETTINGS = (ENV_PREFIX, ENV_PREFIX_TARGET, *BY_NAME, ALIAS_GENERATOR)
THE_SETTINGS_DEFAULTS = {ENV_PREFIX: "", ENV_PREFIX_TARGET: "variable"}
# Whether each target puts the prefix in front of the field's name, and of an alias.
PREFIXED = {"variable": (True, False), "alias": (False, True), "all": (True, True)}
FIELD = "Field"
VALIDATION_ALIAS = "validation_alias"
ALIAS = "alias"
ALIAS_CHOICES = "AliasChoices"
ALIAS_PATH = "AliasPath"
CLASS_VARIABLE = "ClassVar"


def the_variables_declared_twice(
    sources: Mapping[str, str]
) -> dict[str, list[tuple[str, int, str]]]:
    """Every environment variable that more than one settings class declares, by
    the name pydantic-settings reads it under - upper case, since it reads one
    whatever its case - with each declaration as its module, its line and the
    class's field. Empty where every variable is declared once.

    A class reads every field it has, its bases' as much as its own, by the
    names its own configuration gives them (`SETTINGS_CONFIGURATION` says how).
    A field is declared on the line declaring it: a subclass reading an
    inherited field by its base's name declares nothing more, and one reading
    it behind a prefix of its own declares the variable that makes - said as
    the subclass's field, on its base's line. A class is told from another of
    its name by the module declaring it. A name this cannot work out is left
    out, and said by `the_variable_names_not_worked_out` - never guessed.
    """
    declared, _ = the_variables_declared(sources)

    return {variable: sorted((module, line, field) for (module, line), field in where.items())
            for variable, where in sorted(declared.items()) if len(where) > 1}


def the_variable_names_not_worked_out(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every name a settings class gives a variable that `the_variables_declared_twice`
    cannot work out, as its module, its line and what is said there. An alias or
    a configuration's setting spelled other than as a string or a string its
    module names at its top, a configuration that is neither a call nor a dict
    literal or that spreads another, an alias generator naming a field that
    names none, and a base it cannot follow to where it is declared. Empty where
    every name is worked out."""
    _, unread = the_variables_declared(sources)

    return sorted(unread)


class _UnfollowedBaseError(Exception):
    """A class's base that cannot be followed to where it is declared, as its
    module, its line and what is said there."""

    def __init__(self, unread: tuple[str, int, str]) -> None:
        super().__init__(unread)
        self.unread = unread


def the_variables_declared(
    sources: Mapping[str, str]
) -> tuple[dict[str, dict[tuple[str, int], str]], set[tuple[str, int, str]]]:
    """Each variable a settings class reads, upper case, with each line that
    declares it - by its module and line, as the field of the class reading it -
    and each name a class gives a variable that cannot be worked out, as its
    module, its line and what is said there."""
    trees = {module: tree for module, tree in the_trees_of(sources).items()
             if isinstance(tree, ast.Module)}
    named_like_settings = the_settings_classes_in(trees.values())
    classes = {(module, node.name): node for module, tree in trees.items()
               for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    declared: dict[str, dict[tuple[str, int], str]] = {}
    unread: set[tuple[str, int, str]] = set()

    for key in sorted(key for key in classes if key[1] in named_like_settings):
        try:
            if not _reads_the_environment(key, trees, classes):
                continue

            configuration = _the_configuration_of(key, trees, classes)
            fields = _the_fields_held_by(key, trees, classes)
        except _UnfollowedBaseError as error:
            unread.add(error.unread)
            continue

        for field, (module, line, declarer, names) in fields.items():
            variables, cannot = _the_variables_named(field, names, configuration)
            unread.update(cannot)

            for variable in variables if not cannot else []:
                where = declared.setdefault(variable.upper(), {})

                # The class declaring the field is the one to say it by.
                if (module, declarer) == key or (module, line) not in where:
                    where[(module, line)] = f"{key[1]}.{field}"

    return declared, unread


def _reads_the_environment(key: tuple[str, str],
                           trees: Mapping[str, ast.Module],
                           classes: Mapping[tuple[str, str], ast.ClassDef],
                           seen: frozenset[tuple[str, str]] = frozenset()) -> bool:
    """Whether a class is built on `BaseSettings`, however many classes down."""
    for base in _the_bases_of(key, trees, classes):
        if base in classes:
            if base not in seen and _reads_the_environment(base, trees, classes, seen | {key}):
                return True
        elif base[1] == READS_ITS_FIELDS_FROM_THE_ENVIRONMENT:
            return True

    return False


def _the_bases_of(key: tuple[str, str],
                  trees: Mapping[str, ast.Module],
                  classes: Mapping[tuple[str, str], ast.ClassDef]) -> list[tuple[str, str]]:
    """Each base of a class, as the module declaring it and its name - one from
    outside the workspace as the module it is imported from.

    Raises `_UnfollowedBaseError` for a base that cannot be followed there: what a
    class's configuration and fields are depends on every base it has.
    """
    module, name = key
    node = classes[key]
    bases: list[tuple[str, str]] = []

    for base in node.bases:
        held = _the_class_named(base, module, trees, classes)

        if held is None:
            raise _UnfollowedBaseError((module, node.lineno, f"{name}({ast.unparse(base)})"))

        bases.append(held)

    return bases


def _the_class_named(expression: ast.expr, module: str,
                     trees: Mapping[str, ast.Module],
                     classes: Mapping[tuple[str, str], ast.ClassDef]) -> tuple[str, str] | None:
    """The class an expression in `module` names, as the module declaring it and
    its name: declared there, imported by name, or reached through a module it
    imported - a generic one by what it is subscripted on - or `None` where it
    cannot be followed there."""
    if isinstance(expression, ast.Subscript):
        return _the_class_named(expression.value, module, trees, classes)

    dotted = the_dotted_name_of(expression)

    if dotted is None:
        return None

    head, _, rest = dotted.partition(".")

    if not rest and (module, head) in classes:
        return module, head

    for node in trees[module].body:
        for alias in node.names if isinstance(node, ast.Import | ast.ImportFrom) else []:
            bound = alias.asname or alias.name.partition(".")[0]

            if bound != head:
                continue

            if isinstance(node, ast.ImportFrom):
                imported = f"{the_module_imported_by(node, module)}.{alias.name}"
            else:
                imported = alias.name if alias.asname is not None else head

            return _the_class_at(f"{imported}.{rest}" if rest else imported, trees)

    return None


def _the_class_at(dotted: str, trees: Mapping[str, ast.Module]) -> tuple[str, str] | None:
    """The class a dotted name names, as the module declaring it and its name -
    followed through whatever re-exports it - or as the module it names and its
    name where that is outside the workspace. `None` where it is a package of the
    workspace that has no such module, or no such class."""
    path, _, name = dotted.rpartition(".")
    offered_by = the_module_at(path, trees)

    if offered_by is None:
        workspace = {module.partition(".")[0] for module in trees}

        return None if path.partition(".")[0] in workspace else (path, name)

    declared_in = where_declared(name, offered_by, trees)

    return None if declared_in is None else (declared_in, name)


def _the_configuration_of(
    key: tuple[str, str],
    trees: Mapping[str, ast.Module],
    classes: Mapping[tuple[str, str], ast.ClassDef],
    seen: frozenset[tuple[str, str]] = frozenset()
) -> dict[str, str | bool | tuple[str, int, str]]:
    """What a class's configuration says of the names its variables go by: its
    bases', the later base's over the earlier, under what its own `model_config`
    says, under what its class keywords say. A setting that cannot be read is
    held as where it is said, and what is said there."""
    configuration: dict[str, str | bool | tuple[str, int, str]] = {}

    for base in _the_bases_of(key, trees, classes):
        if base in classes:
            if base not in seen:
                configuration.update(_the_configuration_of(base, trees, classes, seen | {key}))
        elif base[1] == READS_ITS_FIELDS_FROM_THE_ENVIRONMENT:
            configuration.update(THE_SETTINGS_DEFAULTS)

    module, name = key
    node = classes[key]
    constants = _the_strings_named_in(trees[module])

    for statement in node.body:
        match statement:
            case (ast.Assign(targets=[ast.Name(id=target)], value=value)
                  | ast.AnnAssign(target=ast.Name(id=target), value=ast.expr() as value)) if (
                    target == SETTINGS_CONFIGURATION):
                configuration.update(_the_naming_settings_in(
                    _the_settings_said_by(value), constants,
                    (module, statement.lineno, f"{name}.{target}: {ast.unparse(value)}")
                ))

    for keyword in node.keywords:
        configuration.update(_the_naming_settings_in(
            None if keyword.arg is None else [(keyword.arg, keyword.value)], constants,
            (module, node.lineno, f"{name}({ast.unparse(keyword)})")
        ))

    return configuration


def _the_settings_said_by(value: ast.expr) -> list[tuple[str, ast.expr]] | None:
    """Each setting a `model_config` says, by its name - a call's keywords or a
    dict literal's entries - or `None` where it is neither, or spreads another."""
    said: list[tuple[object, ast.expr]]

    match value:
        case ast.Call(args=[], keywords=keywords):
            said = [(keyword.arg, keyword.value) for keyword in keywords]
        case ast.Dict(keys=keys, values=values):
            said = [(key.value if isinstance(key, ast.Constant) else None, value)
                    for key, value in zip(keys, values, strict=True)]
        case _:
            return None

    if not all(isinstance(setting, str) for setting, _ in said):
        return None

    return [(setting, value) for setting, value in said if isinstance(setting, str)]


def _the_naming_settings_in(
    said: list[tuple[str, ast.expr]] | None,
    constants: Mapping[str, str],
    where: tuple[str, int, str]
) -> dict[str, str | bool | tuple[str, int, str]]:
    """What these settings say of the names variables go by, each that cannot be
    read held as `where` - and every one of them so where the settings
    themselves cannot be read."""
    if said is None:
        return dict.fromkeys(NAMING_SETTINGS, where)

    naming: dict[str, str | bool | tuple[str, int, str]] = {}

    for setting, value in said:
        if setting in NAMING_SETTINGS:
            read = _the_naming_setting(setting, value, constants)
            naming[setting] = where if read is None else read

    return naming


def _the_naming_setting(setting: str, value: ast.expr,
                        constants: Mapping[str, str]) -> str | bool | None:
    """What one setting says: a prefix or a target as a string, populating by
    name as a flag, and an alias generator as `False` where it is none - `None`
    where it cannot be read, as any alias generator cannot."""
    if setting in BY_NAME:
        return (value.value if isinstance(value, ast.Constant) and isinstance(value.value, bool)
                else None)

    if setting == ALIAS_GENERATOR:
        return False if isinstance(value, ast.Constant) and value.value is None else None

    string = _the_string_in(value, constants)

    return None if setting == ENV_PREFIX_TARGET and string not in PREFIXED else string


def _the_string_in(value: ast.expr, constants: Mapping[str, str]) -> str | None:
    """The string an expression is - spelled out, or named at its module's top -
    or `None` where it is not one this can read."""
    match value:
        case ast.Constant(value=str() as string):
            return string
        case ast.Name(id=name) if name in constants:
            return constants[name]

    return None


def _the_strings_named_in(tree: ast.AST) -> dict[str, str]:
    """Each string a module names at its top, by the name it gives it."""
    named: dict[str, str] = {}

    for statement in getattr(tree, "body", []):
        match statement:
            case (ast.Assign(targets=[ast.Name(id=name)],
                             value=ast.Constant(value=str() as value))
                  | ast.AnnAssign(target=ast.Name(id=name),
                                  value=ast.Constant(value=str() as value))):
                named[name] = value
            case _:
                pass

    return named


def _the_fields_held_by(
    key: tuple[str, str],
    trees: Mapping[str, ast.Module],
    classes: Mapping[tuple[str, str], ast.ClassDef],
    seen: frozenset[tuple[str, str]] = frozenset()
) -> dict[str, tuple[str, int, str, list[str] | tuple[str, int, str] | None]]:
    """Each field a class has, by its name - its bases', the earlier base's over
    the later, under its own - with where it is declared, as the module, the
    line and the class, and the variables it names for itself."""
    fields: dict[str, tuple[str, int, str, list[str] | tuple[str, int, str] | None]] = {}

    for base in reversed(_the_bases_of(key, trees, classes)):
        if base in classes and base not in seen:
            fields.update(_the_fields_held_by(base, trees, classes, seen | {key}))

    module, name = key
    constants = _the_strings_named_in(trees[module])

    for field, line, names in _the_settings_fields_of(classes[key], module, constants):
        fields[field] = (module, line, name, names)

    return fields


def _the_settings_fields_of(
    cls: ast.ClassDef, module: str, constants: Mapping[str, str]
) -> list[tuple[str, int, list[str] | tuple[str, int, str] | None]]:
    """Each field a settings class declares in its own body, its line, and the
    variables it names for itself - `None` where it names none, and where it
    names them some way that cannot be read, its module, its line and what is
    said there."""
    fields: list[tuple[str, int, list[str] | tuple[str, int, str] | None]] = []

    for statement in cls.body:
        if not (isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)):
            continue

        field = statement.target.id
        annotation = statement.annotation
        held = annotation.value if isinstance(annotation, ast.Subscript) else annotation

        if (field == SETTINGS_CONFIGURATION or field.startswith("_")
                or the_name_referred_to(held) == CLASS_VARIABLE):
            continue

        named = _the_alias_said_by(statement)

        if named is None:
            fields.append((field, statement.lineno, None))
            continue

        names = None if named.arg is None else _the_aliases_in(named.value, constants)
        fields.append((field, statement.lineno,
                       (module, statement.lineno, f"{cls.name}.{field}: {ast.unparse(named)}")
                       if names is None else names))

    return fields


def _the_alias_said_by(statement: ast.AnnAssign) -> ast.keyword | None:
    """The keyword a field's `Field(...)` names its variables by - its
    `validation_alias`, or else its `alias`, the last `Field` saying one winning,
    as pydantic merges an `Annotated`'s with the default's - or a `**` spread
    that may say one; `None` where none does."""
    annotation = statement.annotation
    metadata = (annotation.slice.elts[1:]
                if isinstance(annotation, ast.Subscript) and isinstance(annotation.slice, ast.Tuple)
                and the_name_referred_to(annotation.value) == ANNOTATED else [])
    named: ast.keyword | None = None

    for call in [*metadata, statement.value]:
        if not (isinstance(call, ast.Call) and the_name_referred_to(call.func) == FIELD):
            continue

        said = {keyword.arg: keyword for keyword in call.keywords
                if not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)}
        named = said.get(None) or said.get(VALIDATION_ALIAS) or said.get(ALIAS) or named

    return named


def _the_aliases_in(value: ast.expr, constants: Mapping[str, str]) -> list[str] | None:
    """The variables an alias names: a string's one, none for an empty string,
    each choice's of an `AliasChoices` - an `AliasPath` among them by its first
    element - and every string of a lone `AliasPath`. `None` where any of it
    cannot be read."""
    match value:
        case ast.Call(func=func, args=[*choices], keywords=[]) if (
                the_name_referred_to(func) == ALIAS_CHOICES):
            read = [_the_string_in(choice.args[0], constants)
                    if isinstance(choice, ast.Call) and choice.args and not choice.keywords
                    and the_name_referred_to(choice.func) == ALIAS_PATH
                    else _the_string_in(choice, constants)
                    for choice in choices]
            strings = [string for string in read if string is not None]

            return strings if choices and len(strings) == len(read) else None
        case ast.Call(func=func, args=[*steps], keywords=[]) if (
                the_name_referred_to(func) == ALIAS_PATH):
            path = [step for step in steps
                    if not (isinstance(step, ast.Constant) and isinstance(step.value, int))]
            strings = [string for step in path if (string := _the_string_in(step, constants))]

            return strings if steps and len(strings) == len(path) else None

    string = _the_string_in(value, constants)

    return None if string is None else [string] if string else []


def _the_variables_named(
    field: str,
    names: list[str] | tuple[str, int, str] | None,
    configuration: Mapping[str, str | bool | tuple[str, int, str]]
) -> tuple[list[str], set[tuple[str, int, str]]]:
    """The variables a class reads a field from: the names it gives itself,
    behind the class's prefix where its target puts it there, and its field's
    name, behind the prefix where its target puts it there, where it names none
    or the class populates by name. With each part of the class's configuration
    that could not be read and was needed, in place of any variable."""
    if isinstance(names, tuple):
        return [], {names}

    needed = [ENV_PREFIX_TARGET, *(BY_NAME if names else [ALIAS_GENERATOR])]
    cannot = {said for setting in needed
              if isinstance(said := configuration.get(setting), tuple)}

    if cannot:
        return [], cannot

    target = configuration.get(ENV_PREFIX_TARGET, THE_SETTINGS_DEFAULTS[ENV_PREFIX_TARGET])
    by_its_name = not names or any(configuration.get(setting) is True for setting in BY_NAME)
    before_the_name, before_an_alias = PREFIXED[str(target)]
    prefix = configuration.get(ENV_PREFIX, THE_SETTINGS_DEFAULTS[ENV_PREFIX])

    if isinstance(prefix, tuple) and ((by_its_name and before_the_name)
                                      or (names and before_an_alias)):
        return [], {prefix}

    return [
        *(f"{prefix if before_an_alias else ''}{name}" for name in names or []),
        *([f"{prefix if before_the_name else ''}{field}"] if by_its_name else [])
    ], set()


def every_variable_is_declared_once() -> None:
    """Refuses each environment variable more than one settings class declares -
    a vendor's setting a module's settings declare too among them - and each
    name a settings class gives a variable that cannot be worked out, since a
    check passing what it cannot read would pass anything."""
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    twice = the_variables_declared_twice(sources)
    unread = the_variable_names_not_worked_out(sources)

    if unread:
        print(
            "these settings name a variable some way the check on variables declared "
            "twice cannot work out:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {said}"
                for module, line, said in unread
            )
            + "\nSpell it as a string, or a string the module names at its top, on a base "
              "the module declares or imports by name.",
            file=sys.stderr
        )
        sys.exit(1)

    if twice:
        print(
            "these environment variables are declared by more than one settings class:\n"
            + "\n".join(
                f"  {variable}\n"
                + "\n".join(
                    f"      {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {field}"
                    for module, line, field in where
                )
                for variable, where in twice.items()
            )
            + "\nEach variable is declared once, by the package that owns it; whoever else "
              "reads it is handed it as a parameter.",
            file=sys.stderr
        )
        sys.exit(1)
