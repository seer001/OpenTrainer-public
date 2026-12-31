"""macOS notification helper via osascript. No-op on non-macOS or errors."""

from __future__ import annotations

import subprocess
from contextlib import suppress


def notify(title: str, body: str) -> None:
    script = f'display notification "{body}" with title "{title}"'
    with suppress(FileNotFoundError, OSError):
        subprocess.run(["osascript", "-e", script], check=False, capture_output=True)
