# Copyright cocotb contributors
# Licensed under the Revised BSD License, see LICENSE for details.
# SPDX-License-Identifier: BSD-3-Clause

"""Check newsfragments against the rules in docs/source/newsfragments/README.rst."""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Mirrors the towncrier types in pyproject.toml. Towncrier silently ignores a
# file when it does not find a known type in the name.
TYPES = ("feature", "bugfix", "doc", "removal", "change")
NAME_RE = re.compile(rf"[1-9]\d*\.(?:{'|'.join(TYPES)})(?:\.[1-9]\d*)?\.rst")

# A role with a partial path, e.g. :class:`.Timer` or :meth:`start() <.Clock.start>`.
# These resolve now, but not after the release, when backport_release_notes in
# noxfile.py changes them to intersphinx references, which need the full path.
PARTIAL_PATH_RE = re.compile(r":[\w+.:-]+:`(?:[^`<]*<)?~?\.[^`]+`")


def check(path: Path) -> list[str]:
    """Return a message for each problem in a newsfragment."""
    errors = []
    if not NAME_RE.fullmatch(path.name):
        errors.append(
            "name must be <ISSUE_OR_PR>.<TYPE>.rst or <ISSUE_OR_PR>.<TYPE>.<#>.rst, "
            f"where <TYPE> is one of: {', '.join(TYPES)}"
        )

    text = path.read_text(encoding="utf-8").strip()
    if not text:
        errors.append("file is empty")
        return errors

    if "\n" in text:
        errors.append("text must be on a single line")
    if re.match(r"[-*+]\s", text):
        errors.append("text must not start with a bullet point")
    if text[0].islower():
        errors.append("text must start with a capital letter")
    if not text.endswith((".", ".)")):
        errors.append("text must end with a period")
    errors.extend(
        f"{reference} must use the full path to the object"
        for reference in PARTIAL_PATH_RE.findall(text)
    )
    return errors


def main() -> int:
    failed = False
    for arg in sys.argv[1:]:
        for error in check(Path(arg)):
            print(f"{arg}: {error}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
