"""Build and deployment provenance loaded from the packaged release artifact."""

from __future__ import annotations

import json
from importlib import resources
from importlib.metadata import PackageNotFoundError, version
from typing import Any

PACKAGE_NAME = "opentrainer"
BUILD_MANIFEST_NAME = "build_manifest.json"


def package_version() -> str:
    """Return installed package metadata; ``pyproject.toml`` is the only version source."""

    try:
        return version(PACKAGE_NAME)
    except PackageNotFoundError:
        return "0+unknown"


def load_build_manifest() -> dict[str, Any]:
    """Load validated, non-secret artifact provenance with a source-tree fallback."""

    fallback: dict[str, Any] = {
        "package_version": package_version(),
        "git_sha": None,
        "build_id": "development",
        "build_time_utc": None,
        "frontend_tree_hash": None,
        "schema_head": None,
        "algorithm_versions": {},
        "toolchain": {},
        "source": "development",
    }
    try:
        raw = (
            resources.files("opentrainer")
            .joinpath(BUILD_MANIFEST_NAME)
            .read_text(encoding="utf-8")
        )
        value = json.loads(raw)
    except (
        FileNotFoundError,
        ModuleNotFoundError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        OSError,
        TypeError,
    ):
        return fallback
    if not isinstance(value, dict):
        return fallback

    required = {
        "package_version": str,
        "git_sha": str,
        "build_id": str,
        "build_time_utc": str,
        "frontend_tree_hash": str,
        "schema_head": int,
        "algorithm_versions": dict,
        "toolchain": dict,
    }
    if any(not isinstance(value.get(key), expected) for key, expected in required.items()):
        return fallback
    if any(
        not isinstance(key, str) or not isinstance(item, str)
        for field in ("algorithm_versions", "toolchain")
        for key, item in value[field].items()
    ):
        return fallback
    return {**value, "source": "manifest"}
