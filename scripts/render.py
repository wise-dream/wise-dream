#!/usr/bin/env python3
"""Render the generated sections of README.md from data/portfolio.json.

The README is hand-written; only the blocks between
<!-- portfolio:NAME --> and <!-- /portfolio:NAME --> are generated.
The same JSON is meant to feed the personal site, so the two cannot drift.

    python3 scripts/render.py          # rewrite README.md in place
    python3 scripts/render.py --check  # exit 1 if README.md is out of date or a relative link is broken

Standard library only.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "portfolio.json"
README = ROOT / "README.md"

BLOCK = re.compile(r"(<!-- portfolio:(?P<name>[a-z-]+) -->\n)(?P<body>.*?)(<!-- /portfolio:(?P=name) -->)", re.S)


def fail(msg: str) -> None:
    print(f"render: {msg}", file=sys.stderr)
    sys.exit(2)


def validate(data: dict) -> None:
    for key in ("projects", "notes", "measurements"):
        if not isinstance(data.get(key), list):
            fail(f"'{key}' must be a list")
    ids = set()
    for p in data["projects"]:
        for key in ("id", "name", "area", "summary", "points", "stack", "links"):
            if key not in p:
                fail(f"project {p.get('id', '?')}: missing '{key}'")
        if p["id"] in ids:
            fail(f"duplicate project id {p['id']}")
        ids.add(p["id"])
    for m in data["measurements"]:
        for key in ("project", "metric", "value", "measured", "commit", "method"):
            if not m.get(key):
                fail(f"measurement {m.get('metric', '?')}: missing '{key}' (no unsourced numbers)")
        if m["project"] not in ids:
            fail(f"measurement {m['metric']}: unknown project {m['project']}")
    for n in data["notes"]:
        path = ROOT / n["path"]
        if not path.is_file():
            fail(f"note {n['path']} does not exist")


LINK = re.compile(r"\]\(([^)\s]+)\)|(?:src|srcset)=\"([^\"]+)\"")


def check_relative_links() -> list[str]:
    """Every relative link or image in README.md and notes/*.md must point at a file."""
    bad = []
    for doc in [README, *sorted((ROOT / "notes").glob("*.md"))]:
        for m in LINK.finditer(doc.read_text(encoding="utf-8")):
            target = (m.group(1) or m.group(2)).split("#", 1)[0]
            if not target or re.match(r"[a-z]+:", target):
                continue
            if not (doc.parent / target).exists():
                bad.append(f"{doc.relative_to(ROOT)}: {target}")
    return bad


def links(items: list[dict]) -> str:
    return " · ".join(f"[{i['label']}]({i['url']})" for i in items)


def render_projects(data: dict) -> str:
    out = []
    for p in data["projects"]:
        if not p.get("featured", True):
            continue
        out.append(f"### {p['name']}\n")
        out.append(f"*{p['area']}*\n")
        out.append(f"{p['summary']}\n")
        for point in p["points"]:
            out.append(f"- {point}")
        out.append("")
        out.append(f"**Stack:** {p['stack']}<br>")
        out.append(links(p["links"]))
        out.append("")
    return "\n".join(out)


def render_notes(data: dict) -> str:
    out = []
    for n in data["notes"]:
        out.append(f"- [{n['title']}]({n['path']})  \n  {n['summary']}")
    return "\n".join(out) + "\n"


def render_measurements(data: dict) -> str:
    names = {p["id"]: p["name"] for p in data["projects"]}
    out = []
    for m in data["measurements"]:
        out.append(
            f"- **{names[m['project']]}.** {m['metric']}.<br>\n"
            f"  Result: {m['value']}.<br>\n"
            f"  [How it was measured]({m['method']}) · {m['measured']} · `{m['commit'][:7]}`"
        )
    return "\n".join(out) + "\n"


RENDERERS = {
    "projects": render_projects,
    "notes": render_notes,
    "measurements": render_measurements,
}


def main() -> None:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    validate(data)
    text = README.read_text(encoding="utf-8")
    seen = set()

    def sub(m: re.Match) -> str:
        name = m.group("name")
        if name not in RENDERERS:
            fail(f"unknown block {name}")
        seen.add(name)
        return m.group(1) + RENDERERS[name](data) + m.group(4)

    new = BLOCK.sub(sub, text)
    missing = set(RENDERERS) - seen
    if missing:
        fail(f"README.md has no block(s): {', '.join(sorted(missing))}")
    if "--check" in sys.argv:
        if new != text:
            print("README.md is out of date: run python3 scripts/render.py", file=sys.stderr)
            sys.exit(1)
        bad = check_relative_links()
        if bad:
            print("broken relative links:\n  " + "\n  ".join(bad), file=sys.stderr)
            sys.exit(1)
        print("README.md is up to date; relative links resolve")
        return
    README.write_text(new, encoding="utf-8")


if __name__ == "__main__":
    main()
