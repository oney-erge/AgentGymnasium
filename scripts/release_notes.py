"""Print one version's section of CHANGELOG.md. Fails when there is none."""

from __future__ import annotations

import pathlib
import re
import sys


def notes(changelog: str, version: str) -> str:
    match = re.search(rf"(?ms)^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", changelog)
    if not match or not match.group(1).strip():
        raise SystemExit(f"CHANGELOG.md has no notes for {version}")
    return match.group(1).strip() + "\n"


if __name__ == "__main__":
    text = (pathlib.Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    sys.stdout.write(notes(text, sys.argv[1]))
