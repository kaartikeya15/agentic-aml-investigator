"""Render the README progress bar from the checkboxes in ROADMAP.md.

Usage:
  python3 scripts/update_progress.py          # rewrite the block in README.md
  python3 scripts/update_progress.py --check  # exit 1 if README.md is stale (CI)

Counts `- [ ]` and `- [x]` items under each `## Week` heading. Items starting with
"Stretch" are not counted. Standard library only.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROADMAP = ROOT / "ROADMAP.md"
README = ROOT / "README.md"
START, END = "<!-- progress:start -->", "<!-- progress:end -->"
WIDTH = 20


def bar(done: int, total: int, width: int = WIDTH) -> str:
    filled = round(width * done / total) if total else 0
    return "█" * filled + "░" * (width - filled)


def parse(text: str) -> list[tuple[str, int, int]]:
    weeks: list[tuple[str, int, int]] = []
    for line in text.splitlines():
        heading = re.match(r"^## (Week .+)$", line)
        if heading:
            weeks.append((heading.group(1), 0, 0))
            continue
        item = re.match(r"^- \[([ xX])\] (.*)$", line)
        if item and weeks and not item.group(2).startswith("Stretch"):
            name, done, total = weeks[-1]
            weeks[-1] = (name, done + (item.group(1) != " "), total + 1)
    return weeks


def render(weeks: list[tuple[str, int, int]]) -> str:
    done = sum(d for _, d, _ in weeks)
    total = sum(t for _, _, t in weeks)
    pct = round(100 * done / total) if total else 0
    rows = "\n".join(
        f"| {name} | `{bar(d, t, 10)}` {d}/{t} |" for name, d, t in weeks
    )
    return (
        f"{START}\n"
        f"**Progress:** `{bar(done, total)}` **{pct}%** "
        f"({done}/{total} roadmap tasks)\n\n"
        "<details><summary>By week</summary>\n\n"
        "| Phase | Done |\n|---|---|\n"
        f"{rows}\n\n"
        "</details>\n\n"
        "_Generated from `ROADMAP.md` by `scripts/update_progress.py`._\n"
        f"{END}"
    )


def main() -> int:
    readme = README.read_text()
    if START not in readme or END not in readme:
        print("README.md has no progress markers", file=sys.stderr)
        return 1
    block = render(parse(ROADMAP.read_text()))
    head, rest = readme.split(START, 1)
    _, tail = rest.split(END, 1)
    updated = head + block + tail
    if "--check" in sys.argv:
        if updated != readme:
            print(
                "README progress bar is stale: run python3 scripts/update_progress.py",
                file=sys.stderr,
            )
            return 1
        return 0
    README.write_text(updated)
    print(block.splitlines()[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
