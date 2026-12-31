"""macOS Keychain wrapper for Garmin credentials.

Stores passwords under service name `opentrainer`, keyed by email.
Tokens (session cookies) handled separately by garminconnect lib.
"""

from __future__ import annotations

import os
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

KEYRING_SERVICE = "opentrainer"


@dataclass(frozen=True)
class AuthStorageStatus:
    """Non-secret facts about the local credential stores."""

    password_present: bool
    keyring_error: str | None
    token_dir: Path
    token_file_count: int
    token_dir_mode: int | None
    token_files_private: bool
    token_error: str | None


def set_password(email: str, password: str) -> None:
    keyring.set_password(KEYRING_SERVICE, email, password)


def get_password(email: str) -> str | None:
    return keyring.get_password(KEYRING_SERVICE, email)


def delete_password(email: str) -> None:
    with suppress(PasswordDeleteError):
        keyring.delete_password(KEYRING_SERVICE, email)


def inspect_auth_storage(email: str, token_dir: Path) -> AuthStorageStatus:
    """Inspect credential presence and permissions without reading token contents."""

    keyring_error: str | None = None
    try:
        password_present = get_password(email) is not None
    except (KeyringError, OSError) as exc:
        password_present = False
        keyring_error = f"{type(exc).__name__}: {exc}"

    token_dir = Path(token_dir)
    token_error: str | None = None
    token_file_count = 0
    token_dir_mode: int | None = None
    token_files_private = True
    try:
        if token_dir.is_symlink():
            raise OSError("token directory must not be a symbolic link")
        if token_dir.exists():
            if not token_dir.is_dir():
                raise OSError("token path is not a directory")
            if os.name == "posix":
                token_dir_mode = token_dir.stat().st_mode & 0o777
                token_files_private = token_dir_mode == 0o700
            for entry in token_dir.iterdir():
                if entry.is_symlink() or not entry.is_file():
                    token_files_private = False
                    continue
                token_file_count += 1
                if os.name == "posix" and entry.stat().st_mode & 0o077:
                    token_files_private = False
    except OSError as exc:
        token_error = f"{type(exc).__name__}: {exc}"
        token_files_private = False

    return AuthStorageStatus(
        password_present=password_present,
        keyring_error=keyring_error,
        token_dir=token_dir,
        token_file_count=token_file_count,
        token_dir_mode=token_dir_mode,
        token_files_private=token_files_private,
        token_error=token_error,
    )


def clear_token_store(token_dir: Path) -> int:
    """Delete only regular token files from the known token-store directory.

    Unknown nested directories fail closed so this command can never become a
    recursive deletion primitive for a user-controlled path.
    """

    token_dir = Path(token_dir)
    if token_dir.is_symlink():
        raise OSError("refusing to clear a symbolic-link token directory")
    if not token_dir.exists():
        return 0
    if not token_dir.is_dir():
        raise OSError("token path is not a directory")

    entries = list(token_dir.iterdir())
    unsafe = [entry for entry in entries if entry.is_dir() and not entry.is_symlink()]
    if unsafe:
        raise OSError("token directory contains an unexpected nested directory")

    removed = 0
    for entry in entries:
        # unlinking a symlink removes the link itself, never its target.
        if entry.is_symlink() or entry.is_file():
            entry.unlink()
            removed += 1
    token_dir.rmdir()
    return removed
