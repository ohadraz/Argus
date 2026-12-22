#!/usr/bin/env python3
"""
Fails if two of Argus's processes in the compose demos share a database role,
or one of them logs in as the owner.

Each process logs in as its own role, granted only what its code does to the
record (spec §14), and that holds only while each container is handed its own
role and nothing else. So every service of `compose/demo.yml` built for a
process and given Argus's settings has to say `DATABASE_USER: argus_<process>`
and take its password from `<PROCESS>_DATABASE_PASSWORD` - which also keeps two
processes from sharing one, since no two processes share a name. Two services
of one process - the index's first pass and the loop that keeps it current -
share that process's role, as they share its code.

The schema job is the exception, and the other half: it runs as the owner and
is handed every process's password, under `x-database-logins`, to let each role
in. A process the anchor has no password for is a role nothing ever lets in.

Read as text rather than run, for `guard_compose_demo`'s reason: `docker compose
config` would want the `.env` a CI runner does not have.
"""
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_SERVICES = REPO_ROOT / "compose" / "demo.yml"

# Where the services start, and how one is named: two spaces in, a name, a colon.
SERVICES = "services:"
A_SERVICE = re.compile(r"^  ([a-z][a-z0-9-]*):\s*$")

# What a service says about itself: the process its image is built for, whether
# it is given Argus's settings, and who it logs in as.
A_PROCESS_ARGUMENT = re.compile(r"\bPROCESS:\s*(\w+)")
ARGUS_SETTINGS = "<<: *argus\n"
A_USER = re.compile(r"^\s+DATABASE_USER:\s*(\S+)\s*$", re.MULTILINE)
A_PASSWORD = re.compile(r"^\s+DATABASE_PASSWORD:\s*(\S+)\s*$", re.MULTILINE)

# The anchor the schema job is handed every password under, one setting of it,
# and how the schema job merges it in.
LOGINS_ANCHOR = "x-database-logins:"
A_LOGIN = re.compile(r"^  ([A-Z][A-Z0-9_]*)_DATABASE_PASSWORD:")
THE_LOGINS_MERGED = "*database-logins"

# The process that applies the schema, as the owner.
THE_SCHEMA_JOB = "schema"


def the_services(demo: str) -> dict[str, str]:
    """Every service under `services:`, by name, as the text of its block."""
    lines = demo.splitlines(keepends=True)
    start = next((index for index, line in enumerate(lines) if line.rstrip() == SERVICES), None)

    if start is None:
        raise SystemExit(f"{SERVICES} is gone from {DEMO_SERVICES.name}: point this guard at "
                         f"its new home.")

    services: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in lines[start + 1:]:
        if found := A_SERVICE.match(line):
            current = services.setdefault(found.group(1), [])
        elif current is not None:
            current.append(line)

    return {name: "".join(block) for name, block in services.items()}


def the_logins_handed_to_the_schema_job(demo: str) -> set[str]:
    """Every process `x-database-logins` holds a password for, by process."""
    lines = demo.splitlines()
    start = next((index for index, line in enumerate(lines)
                  if line.startswith(LOGINS_ANCHOR)), None)

    if start is None:
        raise SystemExit(f"{LOGINS_ANCHOR} is gone from {DEMO_SERVICES.name}: point this "
                         f"guard at its new home.")

    processes = set()
    for line in lines[start + 1:]:
        found = A_LOGIN.match(line)
        if found is None:
            break
        processes.add(found.group(1).lower())

    return processes


def the_defects(demo: str) -> list[str]:
    """Each way a service of `demo` breaks the rule, said for a person."""
    defects = []
    processes = set()

    for name, block in the_services(demo).items():
        process = A_PROCESS_ARGUMENT.search(block)
        if process is None or ARGUS_SETTINGS not in block:
            continue

        if process.group(1) == THE_SCHEMA_JOB:
            if THE_LOGINS_MERGED not in block:
                defects.append(f"service `{name}` applies the schema and is not handed "
                               f"`{LOGINS_ANCHOR.rstrip(':')}`, so no role is let in")
            continue

        processes.add(process.group(1))
        role = f"argus_{process.group(1)}"
        password = f"{process.group(1).upper()}_DATABASE_PASSWORD"
        user = A_USER.search(block)
        given = A_PASSWORD.search(block)

        if user is None or user.group(1) != role:
            defects.append(f"service `{name}` runs `{process.group(1)}` and logs in as "
                           f"`{user.group(1) if user else 'whatever .env says'}`, "
                           f"not as `{role}`")

        if given is None or password not in given.group(1):
            defects.append(f"service `{name}` runs `{process.group(1)}` and does not take "
                           f"its password from `{password}`")

    for process in sorted(processes - the_logins_handed_to_the_schema_job(demo)):
        defects.append(f"`{LOGINS_ANCHOR.rstrip(':')}` holds no password for `{process}`, "
                       f"so its role is never let in")

    return defects


def main() -> int:
    defects = the_defects(DEMO_SERVICES.read_text(encoding="utf-8"))

    for defect in defects:
        print(f"{DEMO_SERVICES.relative_to(REPO_ROOT).as_posix()}: {defect}")

    if defects:
        print(f"\n{len(defects)} defect(s): each of Argus's processes logs in as its own "
              f"role (spec §14).")
        return 1

    print("Each of Argus's processes in the compose demos logs in as its own role.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
