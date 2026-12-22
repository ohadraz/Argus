#!/usr/bin/env python3
"""
Fails if a box of Argus in the spec's architecture diagram is not something the
workspace has.

Section 6 of `docs/spec-and-architecture.md` draws Argus as boxes, and the table
under the diagram names what each box is: the packages under `modules/` and the
process whose root in `apps` starts it. Prose cannot fail, so a box drawn
inside Argus with nothing behind it goes unnoticed. This makes the drawing
answerable to the tree, in both directions it can drift - a box the table does
not name, a name the table gives that the workspace does not have - and a row
for a box no longer drawn.

Only the `Argus` subgraph is read. The boxes outside it are not Argus's to
have: the Target Environment, the real systems, and the production design this
course project does not build (Vault, the Backoffice, email), which the spec
draws in a subgraph of its own.
"""
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = REPO_ROOT / "docs" / "spec-and-architecture.md"
MODULES = REPO_ROOT / "modules"
PROCESS_ROOTS = MODULES / "apps" / "src" / "apps"

# Where the diagram is: the section's heading, and the fences of its block.
SECTION = "## 6. System Architecture Overview"
NEXT_SECTION = "\n## "
DIAGRAM_START = "```mermaid"
DIAGRAM_END = "```"

# Argus's subgraph, and one box inside it: `ID[label]`, or `ID[(label)]` for a
# store, which Mermaid draws as a cylinder.
ARGUS_SUBGRAPH = re.compile(r'^\s*subgraph Argus\["Argus"\]\s*$')
SUBGRAPH_END = "end"
A_BOX = re.compile(r"^\s*\w+\[\(?(?P<label>[^\]\)]+)\)?\]\s*$")
A_LINE_BREAK = re.compile(r"<br\s*/?>")

# A row of the table under the diagram, and a name in one of its cells.
A_ROW = re.compile(r"^\|(?P<box>[^|]+)\|(?P<packages>[^|]+)\|(?P<process>[^|]+)\|$")
A_HEADER_CELL = "Box"
A_NAME = re.compile(r"`([\w.]+)`")
PROCESS_PREFIX = "apps."


def the_section(spec: str) -> str:
    """Section 6, from its heading to the next section's."""
    start = spec.find(SECTION)

    if start == -1:
        raise SystemExit(f'"{SECTION}" is gone from {SPEC.name}: point this guard at its new home.')

    end = spec.find(NEXT_SECTION, start + len(SECTION))
    return spec[start:end if end != -1 else len(spec)]


def the_boxes(section: str) -> set[str]:
    """The label of every box drawn inside Argus's subgraph."""
    lines = section.splitlines()
    start = next((index for index, line in enumerate(lines) if ARGUS_SUBGRAPH.match(line)), None)

    if start is None:
        raise SystemExit(f"Section 6 of {SPEC.name} draws no Argus subgraph: point this guard at "
                         f"its new home.")

    boxes = set()
    for line in lines[start + 1:]:
        if line.strip() == SUBGRAPH_END:
            return boxes

        found = A_BOX.match(line)
        if found is not None:
            boxes.add(A_LINE_BREAK.sub(" ", found.group("label")).strip())

    raise SystemExit(f"Argus's subgraph in {SPEC.name} never ends.")


def the_table(section: str) -> dict[str, tuple[list[str], list[str]]]:
    """Each row of the table after the diagram: a box, its packages and its
    processes."""
    after = section.split(DIAGRAM_START, 1)[-1].split(DIAGRAM_END, 1)[-1]
    rows: dict[str, tuple[list[str], list[str]]] = {}

    for line in after.splitlines():
        found = A_ROW.match(line.strip())
        if found is None or set(found.group("box").strip()) <= {"-"}:
            continue

        box = found.group("box").strip()
        if box == A_HEADER_CELL:
            continue

        rows[box] = (A_NAME.findall(found.group("packages")),
                     A_NAME.findall(found.group("process")))

    return rows


def what_is_missing(boxes: set[str],
                    table: dict[str, tuple[list[str], list[str]]],
                    modules: Path,
                    process_roots: Path) -> list[str]:
    """Every way the diagram, the table and the workspace disagree."""
    problems = [f"the box {box!r} is drawn and the table names nothing for it"
                for box in sorted(boxes - table.keys())]
    problems += [f"the table names {box!r}, which is not drawn"
                 for box in sorted(table.keys() - boxes)]

    for box, (packages, processes) in sorted(table.items()):
        if not packages and not processes:
            problems.append(f"the box {box!r} is named as nothing")

        problems += [f"the box {box!r} names the package {package!r}, which modules/ does not have"
                     for package in packages
                     if not (modules / package / "src" / package).is_dir()]
        problems += [f"the box {box!r} names the process {process!r}, which apps does not start"
                     for process in processes
                     if not _a_root(process, process_roots)]

    return problems


def _a_root(process: str, process_roots: Path) -> bool:
    """Whether `apps.<process>` is a root that exists, as a module or a package."""
    if not process.startswith(PROCESS_PREFIX):
        return False

    name = process.removeprefix(PROCESS_PREFIX)
    return ((process_roots / f"{name}.py").is_file()
            or (process_roots / name / "__init__.py").is_file())


def main() -> None:
    section = the_section(SPEC.read_text(encoding="utf-8"))
    problems = what_is_missing(the_boxes(section), the_table(section), MODULES, PROCESS_ROOTS)

    if problems:
        print(
            f"Section 6 of {SPEC.relative_to(REPO_ROOT).as_posix()} draws Argus as something "
            f"the workspace does not have:\n" + "\n".join(f"  {problem}" for problem in problems),
            file=sys.stderr
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
