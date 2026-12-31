#!/usr/bin/env python3
"""Fail closed when tracked files contain private Garmin data or notebook output."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

DATABASE_SUFFIXES = (
    ".db",
    ".db-journal",
    ".db-shm",
    ".db-wal",
    ".sqlite",
    ".sqlite-journal",
    ".sqlite-shm",
    ".sqlite-wal",
    ".sqlite3",
    ".sqlite3-journal",
    ".sqlite3-shm",
    ".sqlite3-wal",
)
ACTIVITY_PAYLOAD_SUFFIXES = (
    ".fit",
    ".fit.gz",
    ".gpx",
    ".gpx.gz",
    ".tcx",
    ".tcx.gz",
)
ENCODED_ACTIVITY_PAYLOAD_SUFFIXES = tuple(
    f"{payload}{encoding}"
    for payload in (".fit", ".gpx", ".tcx")
    for encoding in (".b64", ".base64", ".hex")
)
RAW_ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".zip")
GENERATED_REPORT_DIRECTORIES = (
    ("htmlcov",),
    ("playwright-report",),
    ("test-results",),
    ("web", "coverage"),
    ("web", "playwright-report"),
    ("web", "test-results"),
)
PUBLIC_ONLY_FORBIDDEN_DIRECTORIES = {
    ".agents",
    ".aider",
    "." "clau" "de",
    "." "co" "dex",
    ".continue",
    ".cursor",
    ".windsurf",
}
PUBLIC_ONLY_FORBIDDEN_NAMES = {
    "agents.md",
    "clau" "de.md",
    "copilot-instructions.md",
    "gemini.md",
    "handoff.md",
}
PUBLIC_ONLY_FORBIDDEN_PREFIXES = (
    ("docs", "retirement-evidence"),
    ("docs", "screenshots"),
)
MAX_TRACKED_FILE_BYTES = 5 * 1024 * 1024
_SECRET_SIGNATURES = (
    (
        re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "contains a private key",
    ),
    (
        re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
        "contains a cloud access key identifier",
    ),
    (
        re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
        "contains a repository access token",
    ),
    (
        re.compile(rb"\bsk-(?:proj-|svcacct-|ant-)?[A-Za-z0-9_-]{20,}\b"),
        "contains a service access token",
    ),
    (
        re.compile(rb"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "contains a JSON web token",
    ),
    (
        re.compile(rb"https?://[^\s/:]+:[^\s/@]+@"),
        "contains credentials in a URL",
    ),
    (
        re.compile(rb"(?i)authorization\s*:\s*(?:basic|bearer)\s+[A-Za-z0-9._~+/=-]{20,}"),
        "contains an authorization credential",
    ),
)


class PrivacyScannerError(RuntimeError):
    """The repository could not be scanned safely."""


@dataclass(frozen=True)
class Violation:
    path: str
    reason: str
    revision: str | None = None

    def render(self) -> str:
        location = self.path
        if self.revision is not None:
            location = f"{self.revision[:12]}:{location}"
        return f"{location}: {self.reason}"


def _run_git(root: Path, *args: str, text: bool = False) -> bytes | str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
        text=text,
    )
    if result.returncode != 0:
        stderr = result.stderr if text else result.stderr.decode("utf-8", errors="replace")
        detail = stderr.strip() or "unknown git error"
        raise PrivacyScannerError(f"git {' '.join(args)} failed: {detail}")
    return result.stdout


def repository_root(start: Path | None = None) -> Path:
    output = _run_git(start or Path.cwd(), "rev-parse", "--show-toplevel", text=True)
    return Path(str(output).strip()).resolve()


def tracked_paths(root: Path, ref: str | None = None) -> list[str]:
    if ref is None:
        output = _run_git(root, "ls-files", "--cached", "-z")
    else:
        output = _run_git(root, "ls-tree", "-r", "-z", "--name-only", ref)
    assert isinstance(output, bytes)
    return [
        item.decode("utf-8", errors="surrogateescape")
        for item in output.split(b"\0")
        if item
    ]


def tracked_content(root: Path, path: str, ref: str | None = None) -> bytes:
    object_name = f":{path}" if ref is None else f"{ref}:{path}"
    output = _run_git(root, "show", object_name)
    assert isinstance(output, bytes)
    return output


def forbidden_path_reason(path: str) -> str | None:
    candidate = PurePosixPath(path)
    parts = tuple(part.casefold() for part in candidate.parts)
    name = candidate.name.casefold()

    if any(part in PUBLIC_ONLY_FORBIDDEN_DIRECTORIES for part in parts):
        return "contributor-tool state is forbidden in the public repository"
    if name in PUBLIC_ONLY_FORBIDDEN_NAMES:
        return "private handoff or contributor-tool instructions are forbidden"
    if any(parts[: len(prefix)] == prefix for prefix in PUBLIC_ONLY_FORBIDDEN_PREFIXES):
        return "private review evidence is forbidden in the public repository"
    if parts == ("docs", "ux-gap-runalyze.md"):
        return "private product audit evidence is forbidden"
    if name.startswith(".env") and name != ".env.example":
        return "tracked environment files are forbidden"
    if name == "config.toml" and parts != (".streamlit", "config.toml"):
        return "tracked runtime configuration is forbidden"
    if parts and parts[0] in {"data", "logs", "backups"}:
        return "tracked runtime data directories are forbidden"
    if name in {".netrc", ".npmrc", ".pypirc"}:
        return "tracked credential configuration is forbidden"

    if any(name.endswith(suffix) for suffix in DATABASE_SUFFIXES):
        return "tracked database files are forbidden"
    if any(name.endswith(suffix) for suffix in ACTIVITY_PAYLOAD_SUFFIXES):
        return "tracked FIT/GPX/TCX activity payloads are forbidden"
    if any(name.endswith(suffix) for suffix in ENCODED_ACTIVITY_PAYLOAD_SUFFIXES):
        return "reversibly encoded FIT/GPX/TCX payloads are forbidden"
    if "raw" in parts:
        return "files beneath a raw data directory are forbidden"
    if name == "raw" or (
        name.startswith(("raw-", "raw_"))
        and any(name.endswith(suffix) for suffix in RAW_ARCHIVE_SUFFIXES)
    ):
        return "tracked raw data archives are forbidden"
    if name.startswith("lt-report") and name.endswith(".html"):
        return "generated lt-report HTML is forbidden"
    if name == "coverage.json" and len(parts) == 1:
        return "generated coverage reports are forbidden"
    if any(parts[: len(prefix)] == prefix for prefix in GENERATED_REPORT_DIRECTORIES):
        return "generated test and coverage reports are forbidden"
    if (
        parts
        and parts[0] == "reports"
        and "-report" in name
    ):
        return "generated reports are forbidden"
    if (
        len(parts) == 2
        and parts[0] == "docs"
        and name.startswith("project-audit-")
        and name.endswith(".md")
    ):
        return "generated project audit reports are forbidden"
    if len(parts) == 1 and "-report" in name and name.endswith(".html"):
        return "generated root-level HTML reports are forbidden"
    return None


def notebook_reasons(content: bytes) -> list[str]:
    try:
        notebook = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return ["notebook is not valid UTF-8 JSON"]

    if not isinstance(notebook, dict) or not isinstance(notebook.get("cells"), list):
        return ["notebook does not contain a valid cells list"]

    reasons: list[str] = []
    for index, cell in enumerate(notebook["cells"]):
        if not isinstance(cell, dict):
            reasons.append(f"cell {index} is not a JSON object")
            continue
        if cell.get("attachments"):
            reasons.append(f"cell {index} contains attachments")
        if cell.get("cell_type") != "code":
            continue
        if cell.get("outputs"):
            reasons.append(f"code cell {index} contains outputs")
        if cell.get("execution_count") is not None:
            reasons.append(f"code cell {index} has an execution_count")
    return reasons


# A home directory path names the machine's account and, on shared or corporate
# machines, often the person. It is not health data, but it is exactly the kind
# of incidental exposure this scanner exists to catch before publication.
_HOME_PATH_RE = re.compile(rb"/(?:Users|home)/(?!you\b|user\b|username\b)[A-Za-z0-9._-]+/")

# Text formats where a home path is written by a person and can be sanitised.
# Binary and lockfiles are excluded: a path inside them is a build artefact.
_HOME_PATH_SUFFIXES = (".md", ".txt", ".rst", ".toml", ".cfg", ".ini", ".json", ".yml", ".yaml")

# Keep contributor-tool and generated-attribution terms out of the publishable
# tree and commit messages. Fragments keep the scanner's own source from
# tripping the rule it implements.
_PUBLIC_PROVENANCE_MARKERS = tuple(
    marker.casefold()
    for marker in (
        "Clau" "de",
        "Anth" "ropic",
        "Chat" "GPT",
        "Open" "AI",
        "Co" "dex",
        "GitHub " "Copilot",
        "Basic " "Memory",
        "Seer-" "Memory",
        "AI" "-generated",
        "generated by " "AI",
        "generated with " "AI",
        "assistant " "scratch",
        "language " "model",
        "large language " "model",
    )
)


def home_path_reasons(content: bytes) -> list[str]:
    """Absolute home directory paths committed into documentation."""
    found = {match.group(0).decode("utf-8", "replace") for match in _HOME_PATH_RE.finditer(content)}
    return [f"contains an absolute home directory path: {path}…" for path in sorted(found)]


def public_provenance_reasons(content: bytes) -> list[str]:
    """Contributor-tool and generated-attribution markers in publishable text."""

    if b"\0" in content:
        return []
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return []
    lowered = text.casefold()
    return [
        "contains contributor-tool or generated-attribution metadata"
        for marker in _PUBLIC_PROVENANCE_MARKERS
        if marker in lowered
    ][:1]


def secret_reasons(content: bytes) -> list[str]:
    """High-confidence credential signatures, without returning secret values."""

    return [reason for pattern, reason in _SECRET_SIGNATURES if pattern.search(content)]


def scan_tree(root: Path, ref: str | None = None) -> tuple[int, list[Violation]]:
    paths = tracked_paths(root, ref)
    violations: list[Violation] = []
    revision = ref if ref is not None else None

    for path in paths:
        reason = forbidden_path_reason(path)
        if reason is not None:
            violations.append(Violation(path, reason, revision))
        folded = path.casefold()
        try:
            content = tracked_content(root, path, ref)
        except PrivacyScannerError as error:
            violations.append(Violation(path, str(error), revision))
            continue
        if len(content) > MAX_TRACKED_FILE_BYTES:
            violations.append(
                Violation(path, "tracked file exceeds the 5 MiB public limit", revision)
            )
        violations.extend(
            Violation(path, reason, revision) for reason in secret_reasons(content)
        )
        if folded.endswith(".ipynb"):
            violations.extend(
                Violation(path, reason, revision) for reason in notebook_reasons(content)
            )
        else:
            violations.extend(
                Violation(path, reason, revision) for reason in home_path_reasons(content)
            )
            violations.extend(
                Violation(path, reason, revision)
                for reason in public_provenance_reasons(content)
            )
    return len(paths), violations


def revisions(root: Path, revision_spec: str) -> list[str]:
    output = _run_git(root, "rev-list", "--reverse", revision_spec, text=True)
    return [line for line in str(output).splitlines() if line]


def scan_history(root: Path, revision_spec: str) -> tuple[int, list[Violation]]:
    checked = 0
    violations: list[Violation] = []
    for revision in revisions(root, revision_spec):
        count, tree_violations = scan_tree(root, revision)
        checked += count
        violations.extend(tree_violations)
        message = _run_git(root, "show", "-s", "--format=%B", revision)
        assert isinstance(message, bytes)
        violations.extend(
            Violation("<commit-message>", reason, revision)
            for reason in public_provenance_reasons(message)
        )
    return checked, violations


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Reject private data and non-empty notebook output in tracked files."
    )
    parser.add_argument(
        "--root",
        type=Path,
        help="repository root (defaults to the current repository)",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--ref", help="scan the tree at a Git revision instead of the index")
    source.add_argument(
        "--history",
        metavar="REVISION_SPEC",
        help="scan every commit selected by a git rev-list revision specification",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        root = (args.root.resolve() if args.root is not None else repository_root())
        if args.history is not None:
            checked, violations = scan_history(root, args.history)
            source = f"history {args.history}"
        else:
            checked, violations = scan_tree(root, args.ref)
            source = args.ref or "index"
    except PrivacyScannerError as error:
        print(f"privacy scan could not run safely: {error}", file=sys.stderr)
        return 2

    if violations:
        print(f"privacy scan failed for {source}:", file=sys.stderr)
        for violation in violations:
            print(f"- {violation.render()}", file=sys.stderr)
        return 1

    print(f"privacy scan passed for {source}: {checked} tracked files checked")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
