"""Sum the tokens of every model call in a capture's replay log.

Usage:
  python -I -X utf8 tokens_of.py <capture case dir>

Reads db/replay_log.json; a model call is any row whose call_type is not "mcp".
Prints each call's usage and the total of the tokens it read and wrote.

A turn's `input_tokens` is the whole prompt, and the two cache counts are parts
of it, so a call's total is input + output. Captures taken before that held
Anthropic's uncached remainder as `input_tokens` instead, and their total is all
four counts. Nothing in a row names which it holds, but a row whose cache
counts exceed its input can only be the older kind - so a capture holding one
is summed the old way, and the script says which way it summed.
"""

import json
import sys
from pathlib import Path

SHOWN = ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")
SUMMED_NOW = ("input_tokens", "output_tokens")
SUMMED_BEFORE = SHOWN
CACHED = ("cache_write_tokens", "cache_read_tokens")


def usage_in(value: object) -> dict | None:
    if isinstance(value, dict):
        if "usage" in value and isinstance(value["usage"], dict):
            return value["usage"]
        for inner in value.values():
            found = usage_in(inner)
            if found is not None:
                return found
    return None


def count(usage: dict, key: str) -> int:
    return int(usage.get(key) or 0)


def holds_the_uncached_remainder(usage: dict) -> bool:
    return sum(count(usage, key) for key in CACHED) > count(usage, "input_tokens")


def main(argv: list[str]) -> None:
    rows = json.loads((Path(argv[1]) / "db" / "replay_log.json").read_text(encoding="utf-8"))
    calls = [
        (row, row.get("response") if isinstance(row.get("response"), dict) else {})
        for row in rows
        if row.get("call_type") != "mcp"
    ]
    older = any(holds_the_uncached_remainder(usage) for _, usage in calls)
    counted_keys = SUMMED_BEFORE if older else SUMMED_NOW
    total = 0
    for row, usage in calls:
        counted = sum(count(usage, key) for key in counted_keys)
        total += counted
        print(row.get("seq"), row.get("call_type"), row.get("target"),
              {key: usage.get(key) for key in SHOWN}, counted)
    if older:
        print("summed as input + output + both cache counts: input here is the "
              "uncached remainder (a capture from before input held the whole prompt)")
    else:
        print("summed as input + output: input here is the whole prompt")
    print(f"{len(calls)} model calls, {total} tokens")


if __name__ == "__main__":
    main(sys.argv)
