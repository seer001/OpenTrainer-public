import os
import stat
from datetime import date
from unittest.mock import MagicMock, call, patch

import pytest
from garminconnect import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
)

from opentrainer.sources.garmin_api import (
    GarminAPI,
    extract_hr_values,
    extract_spo2_values,
    extract_stress_values,
)


def test_get_activities_paginates_until_empty():
    client = MagicMock()
    client.get_activities.side_effect = [
        [{"activityId": 1}, {"activityId": 2}],
        [{"activityId": 3}],
        [],
    ]
    api = GarminAPI(client)
    out = list(api.get_activities_since(date(2026, 5, 1)))
    assert [a["activityId"] for a in out] == [1, 2, 3]
    assert client.get_activities.call_count == 3


def test_get_activities_stops_when_page_reaches_before_since():
    client = MagicMock()
    client.get_activities.return_value = [
        {
            "activityId": 1,
            "startTimeGMT": "2026-04-30T23:59:59",
        }
    ]

    out = list(GarminAPI(client).get_activities_since(date(2026, 5, 1)))

    assert out == []
    client.get_activities.assert_called_once_with(0, 50)


def test_get_daily_wellness_calls_correct_endpoint():
    client = MagicMock()
    client.get_user_summary.return_value = {"calendarDate": "2026-05-01"}
    api = GarminAPI(client)
    out = api.get_daily_wellness(date(2026, 5, 1))
    assert out["calendarDate"] == "2026-05-01"
    client.get_user_summary.assert_called_once_with("2026-05-01")


def test_login_uses_keychain_password(tmp_path):
    with patch("opentrainer.sources.garmin_api.Garmin") as G, \
         patch("opentrainer.sources.garmin_api.get_password", return_value="pw"):
        client = MagicMock()
        G.return_value = client
        api = GarminAPI.login("user@x.com", token_dir=tmp_path)
        G.assert_called_once_with("user@x.com", "pw", prompt_mfa=None)
        client.login.assert_called_once_with(tokenstore=str(tmp_path))
        assert isinstance(api, GarminAPI)


def test_login_passes_prompt_mfa_callback(tmp_path):
    callback = MagicMock(return_value="123456")
    with patch("opentrainer.sources.garmin_api.Garmin") as G, \
         patch("opentrainer.sources.garmin_api.get_password", return_value="pw"):
        client = MagicMock()
        G.return_value = client
        GarminAPI.login("user@x.com", prompt_mfa=callback, token_dir=tmp_path)
        G.assert_called_once_with("user@x.com", "pw", prompt_mfa=callback)


def test_login_uses_tokenstore_so_cached_session_can_be_reused(tmp_path):
    # We can't verify "resume succeeded" without exercising the real Garmin
    # client (its login() method is what decides whether to load tokens or
    # re-authenticate). But we *can* verify our wrapper forwards the
    # tokenstore path, which is the contract that enables token reuse.
    with patch("opentrainer.sources.garmin_api.Garmin") as G, \
         patch("opentrainer.sources.garmin_api.get_password", return_value="pw"):
        client = MagicMock()
        G.return_value = client
        GarminAPI.login("user@x.com", token_dir=tmp_path)
        client.login.assert_called_once_with(tokenstore=str(tmp_path))


def test_login_with_cached_token_does_not_touch_keychain(tmp_path):
    (tmp_path / "garmin_tokens.json").write_text("{}")
    with patch("opentrainer.sources.garmin_api.Garmin") as garmin, patch(
        "opentrainer.sources.garmin_api.get_password",
    ) as get_password:
        client = MagicMock()
        garmin.return_value = client

        api = GarminAPI.login("user@x.com", token_dir=tmp_path)

    garmin.assert_called_once_with("user@x.com", None, prompt_mfa=None)
    client.login.assert_called_once_with(tokenstore=str(tmp_path))
    get_password.assert_not_called()
    assert isinstance(api, GarminAPI)


def test_login_falls_back_to_keychain_when_cached_token_is_rejected(tmp_path):
    (tmp_path / "garmin_tokens.json").write_text("{}")
    token_client = MagicMock()
    token_client.login.side_effect = GarminConnectAuthenticationError("expired")
    password_client = MagicMock()
    with patch(
        "opentrainer.sources.garmin_api.Garmin",
        side_effect=[token_client, password_client],
    ) as garmin, patch(
        "opentrainer.sources.garmin_api.get_password",
        return_value="pw",
    ) as get_password:
        api = GarminAPI.login("user@x.com", token_dir=tmp_path)

    assert garmin.call_args_list == [
        call("user@x.com", None, prompt_mfa=None),
        call("user@x.com", "pw", prompt_mfa=None),
    ]
    token_client.login.assert_called_once_with(tokenstore=str(tmp_path))
    password_client.login.assert_called_once_with(tokenstore=str(tmp_path))
    get_password.assert_called_once_with("user@x.com")
    assert isinstance(api, GarminAPI)


def test_login_does_not_fall_back_to_keychain_for_connection_failure(tmp_path):
    (tmp_path / "garmin_tokens.json").write_text("{}")
    client = MagicMock()
    client.login.side_effect = GarminConnectConnectionError("offline")
    with patch(
        "opentrainer.sources.garmin_api.Garmin",
        return_value=client,
    ), patch(
        "opentrainer.sources.garmin_api.get_password",
    ) as get_password, pytest.raises(GarminConnectConnectionError, match="offline"):
        GarminAPI.login("user@x.com", token_dir=tmp_path)

    get_password.assert_not_called()


def test_login_creates_token_dir_if_missing(tmp_path):
    nested = tmp_path / "nested" / "tokens"
    assert not nested.exists()
    with patch("opentrainer.sources.garmin_api.Garmin") as G, \
         patch("opentrainer.sources.garmin_api.get_password", return_value="pw"):
        G.return_value = MagicMock()
        GarminAPI.login("user@x.com", token_dir=nested)
    assert nested.is_dir()


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory mode semantics")
def test_login_repairs_token_directory_permissions(tmp_path):
    token_dir = tmp_path / "tokens"
    token_dir.mkdir(mode=0o777)
    token_dir.chmod(0o777)
    with patch("opentrainer.sources.garmin_api.Garmin") as garmin, patch(
        "opentrainer.sources.garmin_api.get_password",
        return_value="pw",
    ):
        garmin.return_value = MagicMock()
        GarminAPI.login("user@x.com", token_dir=token_dir)

    assert stat.S_IMODE(token_dir.stat().st_mode) == 0o700


@pytest.mark.skipif(os.name != "posix", reason="POSIX file mode semantics")
def test_login_secures_written_token_files(tmp_path):
    token_dir = tmp_path / "tokens"
    with patch("opentrainer.sources.garmin_api.Garmin") as garmin, patch(
        "opentrainer.sources.garmin_api.get_password",
        return_value="pw",
    ):
        client = MagicMock()

        def _write_token(*, tokenstore):
            token_file = token_dir / "oauth2_token.json"
            token_file.write_text("{}")
            token_file.chmod(0o644)

        client.login.side_effect = _write_token
        garmin.return_value = client
        GarminAPI.login("user@x.com", token_dir=token_dir)

    token_file = token_dir / "oauth2_token.json"
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600


def test_login_raises_when_password_missing(tmp_path):
    with (
        patch("opentrainer.sources.garmin_api.get_password", return_value=None),
        pytest.raises(RuntimeError, match="No password"),
    ):
        GarminAPI.login("user@x.com", token_dir=tmp_path)


def test_get_intraday_hr_returns_raw_payload():
    client = MagicMock()
    payload = {"heartRateValues": [["2026-05-01T12:00:00Z", 70]], "extra": "keep"}
    client.get_heart_rates.return_value = payload
    api = GarminAPI(client)
    out = api.get_intraday_hr(date(2026, 5, 1))
    # Wrapper returns the raw dict so the caller can archive it to raw/.
    assert out is payload
    client.get_heart_rates.assert_called_once_with("2026-05-01")


@pytest.mark.parametrize(
    ("wrapper", "client_method", "args"),
    [
        ("get_hrv", "get_hrv_data", (date(2026, 5, 1),)),
        ("get_training_status", "get_training_status", (date(2026, 5, 1),)),
        ("get_lactate_threshold_latest", "get_lactate_threshold", ()),
        (
            "get_lactate_threshold_range",
            "get_lactate_threshold",
            (date(2026, 5, 1), date(2026, 5, 2)),
        ),
        ("get_badges", "get_earned_badges", ()),
    ],
)
def test_optional_endpoint_errors_propagate_for_retry(
    wrapper,
    client_method,
    args,
):
    client = MagicMock()
    getattr(client, client_method).side_effect = RuntimeError("temporary 500")
    api = GarminAPI(client)

    with pytest.raises(RuntimeError, match="temporary 500"):
        getattr(api, wrapper)(*args)


def test_extract_hr_values_filters_nulls_iso_timestamps():
    """Older payloads with ISO timestamps pass through unchanged."""
    payload = {
        "heartRateValues": [
            ["2026-05-01T12:00:00Z", 70],
            ["2026-05-01T12:01:00Z", None],
            ["2026-05-01T12:02:00Z", 0],
            ["2026-05-01T12:03:00Z", 72],
        ],
    }
    assert extract_hr_values(payload) == [
        ("2026-05-01T12:00:00Z", 70),
        ("2026-05-01T12:03:00Z", 72),
    ]


def test_extract_hr_values_converts_ms_timestamps_to_iso_utc():
    """Real Garmin payloads use Unix ms; we normalize to ISO UTC."""
    # 1780070400000 ms = 2026-05-29T16:00:00 UTC
    payload = {"heartRateValues": [[1780070400000, 59], [1780070520000, 56]]}
    out = extract_hr_values(payload)
    assert out == [
        ("2026-05-29T16:00:00+00:00", 59),
        ("2026-05-29T16:02:00+00:00", 56),
    ]


def test_extract_hr_values_handles_missing_key():
    assert extract_hr_values({}) == []
    assert extract_hr_values({"heartRateValues": None}) == []


def test_extract_stress_values_drops_negative_and_zero():
    # Garmin uses -1 / -2 to encode "no data" / "device off"; 0 is also unusable.
    payload = {
        "stressValuesArray": [
            ["2026-05-01T12:00:00Z", 25],
            ["2026-05-01T12:01:00Z", -1],
            ["2026-05-01T12:02:00Z", 0],
            ["2026-05-01T12:03:00Z", 40],
        ],
    }
    assert extract_stress_values(payload) == [
        ("2026-05-01T12:00:00Z", 25),
        ("2026-05-01T12:03:00Z", 40),
    ]


def test_extract_stress_values_converts_ms_timestamps():
    payload = {"stressValuesArray": [[1780070400000, 17], [1780070580000, -1]]}
    assert extract_stress_values(payload) == [("2026-05-29T16:00:00+00:00", 17)]


def test_extract_spo2_values_accepts_capital_O_key():
    """Real payload uses `spO2HourlyAverages` (capital O)."""
    payload = {
        "spO2HourlyAverages": [
            [1780070400000, 96],
            [1780074000000, None],
            [1780077600000, 95],
        ],
    }
    assert extract_spo2_values(payload) == [
        ("2026-05-29T16:00:00+00:00", 96),
        ("2026-05-29T18:00:00+00:00", 95),
    ]


def test_extract_spo2_values_lowercase_key_iso_timestamps():
    """Older lowercase-keyed fixtures keep working."""
    payload = {
        "spo2HourlyAverages": [
            ["2026-05-01T02:00:00Z", 96],
            ["2026-05-01T03:00:00Z", None],
            ["2026-05-01T04:00:00Z", 95],
        ],
    }
    assert extract_spo2_values(payload) == [
        ("2026-05-01T02:00:00Z", 96),
        ("2026-05-01T04:00:00Z", 95),
    ]


def test_extract_spo2_values_falls_back_to_single_values():
    """When hourly is empty, fall back to the higher-res `spO2SingleValues`."""
    payload = {
        "spO2HourlyAverages": [],
        "spO2SingleValues": [[1780070400000, 97]],
    }
    assert extract_spo2_values(payload) == [("2026-05-29T16:00:00+00:00", 97)]


def test_a_timestamp_sent_as_a_string_of_digits_is_still_an_epoch():
    """Garmin sends the epoch as an integer, and sometimes as a string.

    `_normalize_ts` returned any string untouched on the assumption that a
    string was always ISO. That wrote 8,442 intraday rows keyed
    "1779465600000", where they sort before every real date and fall outside
    every range query — see migration 028.
    """
    from opentrainer.sources.garmin_api import _normalize_ts

    assert _normalize_ts(1779465600000) == "2026-05-22T16:00:00+00:00"
    assert _normalize_ts("1779465600000") == "2026-05-22T16:00:00+00:00"
    assert _normalize_ts(" 1779465600000 ") == "2026-05-22T16:00:00+00:00"

    # A genuine ISO string still passes through.
    assert _normalize_ts("2026-05-22T16:00:00+00:00") == "2026-05-22T16:00:00+00:00"

    # Anything unusable is dropped by the caller rather than stored as junk.
    assert _normalize_ts(None) is None
    assert _normalize_ts("not-a-time") == "not-a-time"
