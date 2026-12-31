import hashlib
from pathlib import Path

from opentrainer.sources.fit_reader import (
    FitFile,
    find_mount,
    hash_file,
    iter_fit_files,
)


def test_find_mount_returns_first_existing(tmp_path: Path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    b.mkdir()
    assert find_mount([a, b]) == b


def test_find_mount_returns_none_when_no_candidates_exist(tmp_path: Path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    assert find_mount([a, b]) is None


def test_iter_fit_files_walks_garmin_activity_dir(tmp_path: Path):
    activity_dir = tmp_path / "GARMIN" / "Activity"
    activity_dir.mkdir(parents=True)
    f1 = activity_dir / "2026-05-01-06-00-00.fit"
    f2 = activity_dir / "2026-05-02-06-00-00.fit"
    f1.write_bytes(b"FIT1")
    f2.write_bytes(b"FIT2")
    (activity_dir / "ignore.txt").write_text("nope")

    files = sorted(iter_fit_files(tmp_path / "GARMIN"), key=lambda f: f.path.name)
    assert len(files) == 2
    assert all(isinstance(f, FitFile) for f in files)
    assert files[0].kind == "activity"


def test_iter_fit_files_classifies_monitor_and_sleep(tmp_path: Path):
    (tmp_path / "GARMIN" / "Monitor").mkdir(parents=True)
    (tmp_path / "GARMIN" / "Sleep").mkdir(parents=True)
    (tmp_path / "GARMIN" / "Monitor" / "M1.fit").write_bytes(b"M")
    (tmp_path / "GARMIN" / "Sleep" / "S1.fit").write_bytes(b"S")

    files = {f.kind for f in iter_fit_files(tmp_path / "GARMIN")}
    assert {"monitor", "sleep"} <= files


def test_hash_file_deterministic(tmp_path: Path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"hello world")
    h = hash_file(p)
    assert h == hashlib.sha256(b"hello world").hexdigest()
