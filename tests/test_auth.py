import os
from pathlib import Path
from unittest.mock import patch

from opentrainer.auth import (
    KEYRING_SERVICE,
    clear_token_store,
    delete_password,
    get_password,
    inspect_auth_storage,
    set_password,
)


def test_set_and_get_password_round_trip():
    with patch("opentrainer.auth.keyring") as kr:
        store: dict = {}
        kr.set_password.side_effect = lambda s, u, p: store.__setitem__((s, u), p)
        kr.get_password.side_effect = lambda s, u: store.get((s, u))

        set_password("user@example.com", "secret")
        assert get_password("user@example.com") == "secret"
        kr.set_password.assert_called_once_with(KEYRING_SERVICE, "user@example.com", "secret")


def test_get_password_returns_none_when_missing():
    with patch("opentrainer.auth.keyring") as kr:
        kr.get_password.return_value = None
        assert get_password("nobody@example.com") is None


def test_delete_password_swallows_password_not_found():
    import keyring.errors

    with patch("opentrainer.auth.keyring") as kr:
        kr.delete_password.side_effect = keyring.errors.PasswordDeleteError("nope")
        delete_password("user@example.com")  # must not raise


def test_delete_password_calls_keyring_with_service_and_email():
    with patch("opentrainer.auth.keyring") as kr:
        delete_password("user@example.com")
        kr.delete_password.assert_called_once_with(KEYRING_SERVICE, "user@example.com")


def test_inspect_auth_storage_reports_presence_without_reading_tokens(tmp_path: Path):
    token_dir = tmp_path / "tokens"
    token_dir.mkdir(mode=0o700)
    token = token_dir / "oauth2_token.json"
    token.write_text('{"secret": "must-not-be-returned"}')
    token.chmod(0o600)

    with patch("opentrainer.auth.get_password", return_value="present"):
        status = inspect_auth_storage("user@example.com", token_dir)

    assert status.password_present is True
    assert status.token_file_count == 1
    assert status.token_files_private is True
    assert "secret" not in repr(status)
    if os.name == "posix":
        assert status.token_dir_mode == 0o700


def test_inspect_auth_storage_catches_keyring_failure(tmp_path: Path):
    import keyring.errors

    with patch(
        "opentrainer.auth.get_password",
        side_effect=keyring.errors.NoKeyringError("unavailable"),
    ):
        status = inspect_auth_storage("user@example.com", tmp_path / "missing")

    assert status.password_present is False
    assert "NoKeyringError" in (status.keyring_error or "")


def test_clear_token_store_removes_files_and_directory(tmp_path: Path):
    token_dir = tmp_path / "tokens"
    token_dir.mkdir()
    (token_dir / "oauth1_token.json").write_text("{}")
    (token_dir / "oauth2_token.json").write_text("{}")

    assert clear_token_store(token_dir) == 2
    assert not token_dir.exists()


def test_clear_token_store_rejects_nested_directory(tmp_path: Path):
    token_dir = tmp_path / "tokens"
    (token_dir / "unexpected").mkdir(parents=True)

    try:
        clear_token_store(token_dir)
    except OSError as exc:
        assert "unexpected nested directory" in str(exc)
    else:  # pragma: no cover - defensive assertion
        raise AssertionError("nested token directory must fail closed")
    assert token_dir.exists()


def test_clear_token_store_unlinks_symlink_without_touching_target(tmp_path: Path):
    token_dir = tmp_path / "tokens"
    token_dir.mkdir()
    target = tmp_path / "outside.txt"
    target.write_text("keep")
    (token_dir / "link").symlink_to(target)

    assert clear_token_store(token_dir) == 1
    assert target.read_text(encoding="utf-8") == "keep"
