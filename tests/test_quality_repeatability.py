"""Regression: identical EEG samples yield identical quality without mutation."""

import numpy as np

from pipeline.eeg_quality import analyze_quality
from tests.fixtures.eeg_windows import FS, clean_alpha_10hz


def test_quality_is_repeatable_and_preserves_input():
    window = clean_alpha_10hz()
    original = window.copy()
    first = analyze_quality(window, sample_rate=FS)
    second = analyze_quality(window, sample_rate=FS)

    np.testing.assert_array_equal(window, original)
    assert first.label == second.label == "good"
    assert first.score == second.score
    assert first.channel_quality == second.channel_quality
    assert first.artifact_flags == second.artifact_flags == ()
