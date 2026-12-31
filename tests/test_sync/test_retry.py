import pytest

from opentrainer.sync.retry import with_backoff


def test_with_backoff_returns_value_on_first_success():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        return 42

    assert with_backoff(fn, retries=3, base_delay=0) == 42
    assert calls["n"] == 1


def test_with_backoff_retries_then_succeeds():
    calls = {"n": 0}

    def fn():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("nope")
        return "ok"

    assert with_backoff(fn, retries=3, base_delay=0) == "ok"
    assert calls["n"] == 3


def test_with_backoff_raises_after_max_retries():
    def fn():
        raise RuntimeError("always")

    with pytest.raises(RuntimeError, match="always"):
        with_backoff(fn, retries=2, base_delay=0)
