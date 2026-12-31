from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from opentrainer.db.coordination import CoordinationBusy, maintenance_lock


def test_maintenance_lock_coordinates_across_processes(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"
    ready = tmp_path / "child-ready"
    child = (
        "import sys\n"
        "from pathlib import Path\n"
        "from opentrainer.db.coordination import maintenance_lock\n"
        "with maintenance_lock(Path(sys.argv[1])):\n"
        "    Path(sys.argv[2]).write_text('ready', encoding='utf-8')\n"
        "    sys.stdin.read(1)\n"
    )
    process = subprocess.Popen(
        (sys.executable, "-c", child, str(db), str(ready)),
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not ready.is_file():
            if process.poll() is not None:
                assert process.stderr is not None
                pytest.fail(
                    "lock-holder subprocess exited before acquiring the lock:\n"
                    f"{process.stderr.read()}"
                )
            if time.monotonic() >= deadline:
                pytest.fail("lock-holder subprocess did not acquire maintenance lock")
            time.sleep(0.01)
        with pytest.raises(CoordinationBusy), maintenance_lock(db):
            pass
    finally:
        if process.stdin is not None:
            process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=5)
    assert process.stderr is not None
    assert process.returncode == 0, process.stderr.read()


def test_maintenance_lock_is_reentrant_for_one_thread(tmp_path: Path) -> None:
    db = tmp_path / "tracker.db"

    with maintenance_lock(db), maintenance_lock(db):
        assert Path(f"{db}.maintenance.lock").is_file()
