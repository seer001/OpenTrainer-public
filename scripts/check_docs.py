#!/usr/bin/env python3
"""Validate authoritative documentation before a release."""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote

PROJECT_ROOT = Path(__file__).resolve().parents[1]
AUTHORITATIVE_DOCUMENTS = (
    Path("README.md"),
    Path("PRODUCT_CHARTER.md"),
    Path("CAPABILITY_MATRIX.md"),
    Path("ROADMAP.md"),
    Path("CHANGELOG.md"),
    Path("docs/README.md"),
    Path("docs/migration-react.md"),
    Path("docs/privacy.md"),
    Path("docs/public-release-workflow.md"),
    Path("docs/react-architecture.md"),
    Path("docs/adr/README.md"),
)
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")


def _relative_link_target(document: Path, raw_target: str) -> Path | None:
    target = raw_target.strip().strip("<>")
    if not target or target.startswith(("#", "http://", "https://", "mailto:")):
        return None
    path_part = unquote(target.split("#", 1)[0])
    if not path_part:
        return None
    return (document.parent / path_part).resolve()


def validate_documentation(root: Path = PROJECT_ROOT) -> list[str]:
    errors: list[str] = []
    documents = list(AUTHORITATIVE_DOCUMENTS)
    adr_directory = root / "docs/adr"
    adrs = sorted(adr_directory.glob("[0-9][0-9][0-9][0-9]-*.md"))
    documents.extend(path.relative_to(root) for path in adrs)

    for relative in documents:
        document = root / relative
        if not document.is_file():
            errors.append(f"{relative}: required authoritative document is missing")
            continue
        body = document.read_text(encoding="utf-8")
        if "npm run build:package" in body:
            errors.append(
                f"{relative}: obsolete build:package command bypasses the release builder"
            )
        for raw_target in MARKDOWN_LINK.findall(body):
            target = _relative_link_target(document, raw_target)
            if target is not None and not target.exists():
                errors.append(f"{relative}: broken relative link {raw_target!r}")

    index_path = adr_directory / "README.md"
    if index_path.is_file():
        index = index_path.read_text(encoding="utf-8")
        for adr in adrs:
            if f"({adr.name})" not in index:
                errors.append(f"docs/adr/README.md: missing index entry for {adr.name}")

    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        errors.append("pyproject.toml: missing package version source")
        return errors
    with pyproject.open("rb") as handle:
        version = tomllib.load(handle).get("project", {}).get("version")
    if not isinstance(version, str) or not SEMVER.fullmatch(version):
        errors.append("pyproject.toml: project.version is not a valid semantic version")
    else:
        roadmap = (root / "ROADMAP.md").read_text(encoding="utf-8")
        changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
        if f"`{version}`" not in roadmap:
            errors.append(f"ROADMAP.md: current package version {version} is not listed")
        if f"`{version}`" not in changelog:
            errors.append(f"CHANGELOG.md: current package version {version} is not referenced")
        if "## [Unreleased]" not in changelog:
            errors.append("CHANGELOG.md: missing [Unreleased] section")
    return errors


def main() -> int:
    errors = validate_documentation()
    if errors:
        print("documentation preflight failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print("documentation preflight passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
