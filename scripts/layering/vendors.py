"""That a vendor is named by its adapter alone."""
import ast
import re
import sys
from collections.abc import Collection, Mapping

from scripts.layering.lists import ALLOWED_BESIDE_ITS_OWN, VENDORS, WIRING
from scripts.layering.reading import (
    INIT,
    the_classes_built_on,
    the_name_referred_to,
    the_names_imported_as,
    the_names_in,
    the_prose_in,
    the_trees_of,
)
from scripts.layering.workspace import REPOSITORY, is_within, the_shipped_modules

# A word, as `VENDORS` reads one: a run of capitals not starting a capitalised
# word (`CD` in `ArgoCD`), a word with or without its capital, or a number.
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")

# The kernel's base for an adapter's settings, which is how a module says it is an
# adapter: where a vendor is reached is a setting.
AN_ADAPTER_S_SETTINGS = "AdapterSettings"


def _the_vendors_in(text: str) -> set[str]:
    """Every vendor `text` names: a spelling of it found as whole words in a
    row among the words `text` is made of."""
    words = [word.lower() for word in WORD.findall(text)]

    return {
        vendor
        for vendor, spellings in VENDORS.items()
        for spelling in spellings
        if _in_a_row(spelling.split(), words)
    }


def _in_a_row(spelling: list[str], words: list[str]) -> bool:
    """Whether `spelling`'s words appear in `words` one after another."""
    return any(words[start:start + len(spelling)] == spelling
               for start in range(len(words) - len(spelling) + 1))


def _what_names_a_vendor(source: str) -> list[tuple[int, str, str]]:
    """Each line of `source` that names a vendor in code, with the vendor and
    what named it - once per line, vendor and name."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    prose = the_prose_in(tree)
    named: set[tuple[int, str, str]] = set()

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)

        for name in the_names_in(node):
            named.update((line, vendor, name) for vendor in _the_vendors_in(name))

        if isinstance(node, ast.Constant) and id(node) not in prose:
            # A header or a signature is as often bytes as it is text.
            text = (node.value.decode("utf-8", "replace") if isinstance(node.value, bytes)
                    else node.value if isinstance(node.value, str) else "")
            # Line by line, so a long string - a query, a schema - is reported at
            # the line that names the vendor, quoting that line.
            named.update(
                (line + offset, vendor, said.strip())
                for offset, said in enumerate(text.splitlines() or [text])
                for vendor in _the_vendors_in(said)
            )

    return sorted(named)


def whose_adapter(module: str) -> set[str]:
    """The vendors a module is the adapter of: those a part of its dotted name
    is named for - `chat_platform.slack_posting`, `vector_store_qdrant.indexing`."""
    return _the_vendors_in(module)


def the_vendors_named_outside_their_adapter(
    sources: Mapping[str, str],
    wiring: Collection[str] = WIRING,
    allowed: Mapping[str, frozenset[str]] = ALLOWED_BESIDE_ITS_OWN
) -> list[tuple[str, int, str, str]]:
    """Every place a shipped module names a vendor it is not the adapter of, as
    the module, the line, the vendor and what named it.

    `sources` is each module's source by its dotted name, which is what says
    whose adapter it is. Named in code - an identifier, an import, a keyword, a
    string a function is handed - and not in prose: a docstring saying what Argo
    CD does is an explanation, and the module it is in still speaks Argus's
    words. `wiring` is the modules that may name any vendor, and `allowed` the
    vendors each other module may name beside its own - the debts `NOT_YET`
    lists, and the vendors an adapter's own vendor's wire names.

    Empty where every vendor is named by its adapter alone.
    """
    return [
        (module, line, vendor, said)
        for module, source in sorted(sources.items())
        if not is_within(module, wiring)
        for line, vendor, said in _what_names_a_vendor(source)
        if vendor not in whose_adapter(module) | allowed.get(module, frozenset())
    ]


def the_stale_allowances(sources: Mapping[str, str],
                         wiring: Collection[str] = WIRING,
                         allowed: Mapping[str, frozenset[str]] = ALLOWED_BESIDE_ITS_OWN
                         ) -> list[str]:
    """Every wiring package nothing under which names a vendor, or that is not
    there at all, and every vendor a module is allowed that it no longer names -
    an allowance outliving its reason, which would let that vendor back in
    without anybody deciding it should."""
    return sorted(
        [package for package in wiring
         if not any(is_within(module, {package}) and _what_names_a_vendor(source)
                    for module, source in sources.items())]
        + [f"{module}: {vendor}" for module, vendors in allowed.items()
           for vendor in sorted(vendors)
           if module not in sources
           or vendor not in {named for _, named, _ in _what_names_a_vendor(sources[module])}]
    )


def every_vendor_is_named_by_its_adapter_alone() -> None:
    """Refuses a shipped module naming a vendor past its port, and an allowance
    nothing uses any more."""
    modules = the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    named = the_vendors_named_outside_their_adapter(sources)
    stale = the_stale_allowances(sources)

    if named:
        print(
            "these name a vendor outside its adapter:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> "
                f"{said!r} names {vendor}"
                for module, line, vendor, said in named
            )
            + "\nSay it in Argus's words, and let the adapter - a module named for the "
              "vendor - be the one place the vendor is named.",
            file=sys.stderr
        )
        sys.exit(1)

    if stale:
        print(
            "these allowances outlive their reason - wiring naming no vendor, a vendor "
            "the module no longer names, or a module that is not there:\n"
            + "\n".join(f"  {module}" for module in stale)
            + "\nTake them out of `WIRING`, `NOT_YET` or `SAID_ON_ITS_VENDOR_S_WIRE` in "
              "scripts/layering/lists.py.",
            file=sys.stderr
        )
        sys.exit(1)


def the_adapters_in(sources: Mapping[str, str]) -> set[str]:
    """Every module that declares a class on `AdapterSettings`, directly or on
    another such class, however its base is named."""
    trees = the_trees_of(sources)
    bases = {AN_ADAPTER_S_SETTINGS} | the_classes_built_on(trees.values(), AN_ADAPTER_S_SETTINGS)
    declaring: set[str] = set()

    for module, tree in trees.items():
        imported_as = the_names_imported_as(tree)

        if any(imported_as.get(name, name) in bases
               for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
               for base in node.bases
               if (name := the_name_referred_to(base)) is not None):
            declaring.add(module.removesuffix(f".{INIT}"))

    return declaring
