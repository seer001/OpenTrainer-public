from unittest.mock import patch

from opentrainer.notify import notify


def test_notify_calls_osascript():
    with patch("opentrainer.notify.subprocess.run") as run:
        notify("Title", "Body")
        run.assert_called_once()
        args = run.call_args[0][0]
        assert args[0] == "osascript"
        assert "-e" in args
        assert any("display notification" in a for a in args)


def test_notify_swallows_errors():
    with patch("opentrainer.notify.subprocess.run", side_effect=FileNotFoundError):
        notify("T", "B")  # must not raise
