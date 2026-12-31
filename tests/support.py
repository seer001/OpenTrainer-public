"""Shared helpers for reading command-line output in assertions."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def plain_output(output: str) -> str:
    """Console output with colour escapes removed.

    Rich emits ANSI when it believes a terminal is attached, which CI runners
    advertise and a local shell often does not. The escapes land *inside* words
    — `--dry-run` becomes `-\x1b[0m\x1b[1;36m-dry` — so an assertion that reads
    fine locally fails only on CI. Every assertion against Rich output should go
    through this.
    """
    return _ANSI_RE.sub("", output)


def assert_private_mode(path: Path, expected: int) -> None:
    """Assert a POSIX permission set, on the platforms that have one.

    ``opentrainer.cli._set_private_mode`` deliberately does nothing off POSIX:
    Windows has no mode bits, ``os.chmod`` there only toggles the read-only
    attribute, and every file reports 0o666 and every directory 0o777
    regardless. Access on Windows is an ACL question the CLI does not attempt
    to answer, so this checks the guarantee exactly where it is made.
    """
    if os.name != "posix":
        return
    assert stat.S_IMODE(path.stat().st_mode) == expected, (
        f"{path} is {stat.S_IMODE(path.stat().st_mode):#o}, expected {expected:#o}"
    )
