import numpy as np

from opentrainer.analysis.dfa import compute_dfa_estimate, detect_hrvt, rolling_alpha1


def test_detect_hrvt_finds_crossing():
    hr = np.linspace(120, 180, 25)
    a1 = np.linspace(1.2, 0.3, 25)
    assert abs(detect_hrvt(a1, hr, 0.75) - 150.0) < 1.0
    assert abs(detect_hrvt(a1, hr, 0.50) - 166.7) < 1.0


def test_detect_hrvt_no_crossing_returns_none():
    hr = np.linspace(120, 180, 25)
    assert detect_hrvt(np.full(25, 1.0), hr, 0.5) is None


def test_detect_hrvt_drops_nan():
    hr = np.array([120.0, np.nan, 150.0, 170.0])
    a1 = np.array([1.0, 0.9, 0.7, 0.4])
    out = detect_hrvt(a1, hr, 0.75)
    assert out is not None and 120 < out < 150


def test_rolling_alpha1_windows():
    rng = np.random.default_rng(0)
    rr = 600 + 8 * rng.standard_normal(500)
    out = rolling_alpha1(rr, window_s=120.0, step_s=60.0)
    assert len(out) >= 2
    for center_s, a1 in out:
        assert center_s > 0 and 0.0 < a1 < 2.0


def test_compute_dfa_estimate_ramp_detects_hrvt():
    rng = np.random.default_rng(7)
    rr, t = [], 0.0
    hr_t, hr_v, pace_t, pace_v = [], [], [], []
    for stage in range(20):
        hr_now = 120 + stage * 3
        rr_mean = 60000.0 / hr_now
        beats = int(60 / (rr_mean / 1000))
        white = rng.standard_normal(beats)
        if stage > 8:
            series = rr_mean + 12 * white
        else:
            series = rr_mean + 6 * np.cumsum(white) / np.sqrt(beats)
        for v in series:
            rr.append(float(v))
            t += v / 1000.0
            hr_t.append(t)
            hr_v.append(hr_now)
            pace_t.append(t)
            pace_v.append(360 - stage * 6)
    row = compute_dfa_estimate(rr, hr_t, hr_v, pace_t, pace_v, activity_id=42)
    assert row["method"] == "dfa_a1"
    assert row["activity_id"] == 42
    assert row["artifact_pct"] is not None
    assert row["alpha1_mean"] is not None
    assert row["quality"] in ("ok", "low", "insufficient")


def test_compute_dfa_estimate_too_short_is_insufficient():
    row = compute_dfa_estimate(
        [800.0] * 5,
        [0, 1],
        [120, 121],
        [0, 1],
        [300, 300],
        activity_id=9,
    )
    assert row["quality"] == "insufficient"
    assert row["hrvt1_bpm"] is None and row["hrvt2_bpm"] is None
