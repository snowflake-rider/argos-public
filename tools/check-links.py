#!/usr/bin/env python3
"""Check every relative link and heading anchor in the repository's Markdown files.

A link fails when its file is missing, or when it names a heading (#slug) that
the target Markdown file does not have. Line anchors (#L12) are not checked.
Targets listed in tools/check-links.ignore are known to be absent from this
public copy (backups, recordings, removed code) and are skipped.

Usage: python3 tools/check-links.py
Exit status: 0 when every link resolves, 1 otherwise.
"""
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORE = ROOT / "tools/check-links.ignore"
LINK = re.compile(r"\]\(([^)\s]+)\)")
FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def slug(text):
    """GitHub's heading anchor: lowercase, spaces to hyphens, punctuation dropped."""
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    out = []
    for ch in text.strip().lower():
        if ch == " ":
            out.append("-")
        elif ch in "-_" or unicodedata.category(ch)[0] in "LN" or unicodedata.category(ch) in ("Mn", "Mc"):
            out.append(ch)
    return "".join(out)


def anchors(path, cache={}):
    if path not in cache:
        found, seen, in_fence = set(), {}, False
        for line in path.read_text(encoding="utf-8").split("\n"):
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            match = None if in_fence else HEADING.match(line)
            if match:
                base = slug(match.group(2))
                count = seen.get(base, 0)
                seen[base] = count + 1
                found.add(base if count == 0 else f"{base}-{count}")
        found.update(re.findall(r'<a\s+(?:name|id)="([^"]+)"', path.read_text(encoding="utf-8")))
        cache[path] = found
    return cache[path]


def main():
    ignored = set()
    if IGNORE.exists():
        ignored = {l.strip() for l in IGNORE.read_text().split("\n") if l.strip() and not l.startswith("#")}
    files = subprocess.run(["git", "ls-files", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    problems, checked = [], 0
    for name in files:
        source = ROOT / name
        in_fence = False
        for number, line in enumerate(source.read_text(encoding="utf-8").split("\n"), 1):
            if FENCE.match(line):
                in_fence = not in_fence
            if in_fence:
                continue
            for target in LINK.findall(line):
                if re.match(r"^[a-z][a-z0-9+.-]*:", target):
                    continue
                path, _, fragment = target.partition("#")
                resolved = (source.parent / path).resolve() if path else source
                checked += 1
                try:
                    relative = resolved.relative_to(ROOT).as_posix()
                except ValueError:
                    problems.append(f"{name}:{number}: {target} leaves the repository")
                    continue
                if any(relative == i.rstrip("/") or relative.startswith(i.rstrip("/") + "/") for i in ignored):
                    continue
                if not resolved.exists():
                    problems.append(f"{name}:{number}: {target} does not exist")
                elif fragment and resolved.suffix == ".md" and not re.fullmatch(r"L\d+(-L\d+)?", fragment):
                    if fragment not in anchors(resolved):
                        problems.append(f"{name}:{number}: {target} has no heading #{fragment}")
    for problem in problems:
        print(problem)
    print(f"{checked} links checked, {len(problems)} broken")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
