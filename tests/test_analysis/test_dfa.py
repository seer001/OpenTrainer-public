import numpy as np

from opentrainer.analysis.dfa import correct_artifacts, dfa_alpha1


def _pink(n, rng):
    f = np.fft.rfftfreq(n)
    f[0] = f[1]
    spec = (rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size)) / np.sqrt(f)
    x = np.fft.irfft(spec, n)
    return 800 + 30 * (x / x.std())


def test_dfa_alpha1_white_noise_low():
    rng = np.random.default_rng(1)
    white = 800 + 30 * rng.standard_normal(1000)
    a = dfa_alpha1(white)
    assert a is not None and a < 0.75


def test_dfa_alpha1_pink_noise_near_one():
    rng = np.random.default_rng(2)
    a = dfa_alpha1(_pink(1200, rng))
    assert abs(a - 1.0) < 0.2


def test_dfa_alpha1_brownian_near_1_5():
    rng = np.random.default_rng(3)
    brown = 800 + np.cumsum(rng.standard_normal(1000))
    a = dfa_alpha1(brown)
    assert abs(a - 1.5) < 0.2


def test_dfa_alpha1_too_short_returns_none():
    assert dfa_alpha1([800.0] * 10) is None


def test_correct_artifacts_detects_and_fixes_ectopics():
    rng = np.random.default_rng(0)
    clean = 600 + 10 * rng.standard_normal(300)
    dirty = clean.copy()
    ect = rng.choice(300, 9, replace=False)
    dirty[ect] = dirty[ect] * 0.5
    corrected, pct = correct_artifacts(dirty)
    assert abs(pct - 0.03) < 0.02
    assert np.abs(corrected[ect] - clean[ect]).max() < 60


def test_correct_artifacts_clean_series_low_pct():
    rng = np.random.default_rng(5)
    clean = 600 + 8 * rng.standard_normal(200)
    _, pct = correct_artifacts(clean)
    assert pct < 0.03


def test_correct_artifacts_all_bad_returns_unmodified():
    # degenerate: <2 good beats -> can't interpolate, returns input unmodified, high pct
    rr = np.array([600.0, 300.0, 300.0])
    corrected, pct = correct_artifacts(rr)
    assert pct >= 2 / 3
    assert np.array_equal(corrected, rr)


def test_correct_artifacts_flags_and_interpolates_nan():
    rr = np.array([600.0, np.nan, 605.0, 598.0, 602.0, 601.0, 599.0])
    corrected, pct = correct_artifacts(rr)
    assert pct > 0
    assert not np.isnan(corrected).any()  # NaN interpolated away


def test_correct_artifacts_dense_cluster_underdetected():
    # documented limitation: a long run of artifacts escapes local-median detection
    rng = np.random.default_rng(11)
    rr = 600 + 8 * rng.standard_normal(1000)
    rr[400:420] = 300.0  # 20 consecutive ectopics (> 2*win)
    _, pct = correct_artifacts(rr)
    assert pct * 1000 < 20  # interior of the cluster is not flagged
