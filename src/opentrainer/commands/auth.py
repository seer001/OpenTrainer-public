"""Credential-related CLI command implementations."""

from __future__ import annotations

import typer
from rich.console import Console

from opentrainer.config import Config


def auth_status(cfg: Config, console: Console) -> None:
    """Show non-secret credential-store state and privacy permissions."""

    from opentrainer.auth import inspect_auth_storage
    from opentrainer.sources.garmin_api import DEFAULT_TOKEN_DIR

    status = inspect_auth_storage(cfg.garmin_email, DEFAULT_TOKEN_DIR)
    ok = True

    if status.keyring_error is not None:
        console.print(f"[red]x[/] Keychain unavailable: {status.keyring_error}")
        ok = False
    elif status.password_present:
        console.print(f"[green]ok[/] Keychain password present for {cfg.garmin_email}")
    else:
        console.print(f"[red]x[/] No Keychain password for {cfg.garmin_email}; run `init`")
        ok = False

    if status.token_error is not None:
        console.print(f"[red]x[/] Token store unavailable: {status.token_error}")
        ok = False
    elif status.token_file_count == 0:
        console.print(f"[yellow]...[/] No cached Garmin session tokens at {status.token_dir}")
    elif status.token_files_private:
        console.print(
            f"[green]ok[/] {status.token_file_count} cached token file(s), "
            f"owner-only at {status.token_dir}"
        )
    else:
        console.print(
            f"[red]x[/] Cached token permissions or contents are unsafe at "
            f"{status.token_dir}"
        )
        ok = False

    raise typer.Exit(0 if ok else 1)


def auth_logout(cfg: Config, console: Console, *, yes: bool) -> None:
    """Revoke this app's local Garmin session by clearing credentials."""

    from keyring.errors import KeyringError

    from opentrainer.auth import clear_token_store, delete_password
    from opentrainer.sources.garmin_api import DEFAULT_TOKEN_DIR

    if not yes:
        console.print("[red]x[/] Refusing to clear credentials without explicit `--yes`.")
        raise typer.Exit(code=2)

    errors: list[str] = []
    try:
        delete_password(cfg.garmin_email)
        console.print(f"[green]ok[/] Removed Keychain password for {cfg.garmin_email}")
    except (KeyringError, OSError) as exc:
        errors.append(f"Keychain: {type(exc).__name__}: {exc}")

    try:
        removed = clear_token_store(DEFAULT_TOKEN_DIR)
        console.print(f"[green]ok[/] Removed {removed} cached Garmin token file(s)")
    except OSError as exc:
        errors.append(f"token store: {type(exc).__name__}: {exc}")

    for error in errors:
        console.print(f"[red]x[/] {error}")
    raise typer.Exit(1 if errors else 0)
__all__ = ["auth_logout", "auth_status"]
