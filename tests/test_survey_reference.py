from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from survey_reference import TuneEpoch, first_stable_tick, stitch, survey, tune_centres

RATE = 56e6
BIN_HZ = RATE / 1024
LO = 100e6


def report(tag, sequence, tick, tone_bin, *, flags=0, level=1000, average_log2=0):
    mean = [1] * 1024
    peak = [1] * 1024
    mean[tone_bin % 1024] = level
    peak[tone_bin % 1024] = level * 2
    return {"channel": 0, "tag": tag, "sequence": sequence, "tick": tick,
            "mean_power": mean, "peak_power": peak, "flags": flags,
            "average_log2": average_log2}


def test_known_tone_stitches_across_overlapping_actual_lo_readbacks():
    epochs = [TuneEpoch(1, LO, 100), TuneEpoch(2, LO + 256 * BIN_HZ, 300)]
    reports = [report(1, 0, 100, 182), report(2, 1, 300, -74)]
    frequency = LO + np.arange(-600, 850) * BIN_HZ
    result = stitch(reports, epochs, frequency, RATE)
    peak = np.nanargmax(result["mean_power"])
    assert frequency[peak] == LO + 182 * BIN_HZ
    assert result["mean_power"][peak] == 1000
    assert result["peak_power"][peak] == 2000
    assert not result["covered"][0] and not result["covered"][-1]


def test_filters_bad_tag_settling_clipping_and_duplicates_at_tick_wrap():
    epochs = [TuneEpoch(7, LO, 5)]
    good = report(7, 3, 6, 12)
    reports = [report(7, 0, 2**64 - 3, 172), report(8, 1, 6, 224),
               report(7, 2, 6, 314, flags=2), good, good]
    frequency = LO + np.arange(-400, 401) * BIN_HZ
    result = stitch(reports, epochs, frequency, RATE)
    assert result["accepted_reports"] == 1
    assert result["rejected_reports"] == {
        "unknown_tag": 1, "settling": 1, "status": 1, "duplicate": 1,
    }
    assert frequency[np.nanargmax(result["mean_power"])] == LO + 12 * BIN_HZ


def test_tune_schedule_covers_requested_span_with_taper_margin():
    low, high = 70e6, 6e9
    centres = tune_centres(low, high, RATE)
    assert centres[0] - low < 0.42 * RATE
    assert high - centres[-1] < 0.42 * RATE
    assert np.diff(centres).max() <= 0.37 * RATE + 1e-6


def test_weight_intra_tune_mean_by_number_of_fft_frames():
    epochs = [TuneEpoch(1, LO, 100)]
    reports = [report(1, 0, 100, 0, level=40), report(1, 1, 1124, 0, level=20, average_log2=2)]
    result = stitch(reports, epochs, [LO], RATE)
    assert result["mean_power"][0] == 24
    assert result["peak_power"][0] == 80


@pytest.mark.parametrize("average_log2", [-1, 17, 0.5, True])
def test_reject_invalid_average_length(average_log2):
    with pytest.raises(ValueError, match="averaging length"):
        stitch([report(1, 0, 100, 0, average_log2=average_log2)], [TuneEpoch(1, LO, 100)], [LO], RATE)


def test_survey_uses_measured_settling_and_actual_lo_for_each_step():
    low, high = LO - 20e6, LO + 40e6
    expected_centres = tune_centres(low, high, RATE)
    actual_centres = [LO, LO + 256 * BIN_HZ]
    events = []

    def tune(requested_hz):
        step = len(events) // 2
        events.append(("tune", requested_hz))
        return actual_centres[step], (step + 1) * 4096

    def collect(tag):
        step = len(events) // 2
        events.append(("collect", tag))
        tick = (step + 1) * 4096
        return [
            report(tag, 0, tick - 1, 0, level=10_000),
            report(tag, 1, tick, 182 - 256 * step),
        ]

    frequencies = LO + np.arange(-400, 650) * BIN_HZ
    result = survey(low, high, RATE, frequencies, tune, collect, first_tag=2**32 - 1)
    assert events == [
        ("tune", expected_centres[0]), ("collect", 2**32 - 1),
        ("tune", expected_centres[1]), ("collect", 0),
    ]
    assert result["epochs"] == [TuneEpoch(2**32 - 1, actual_centres[0], 4096),
                                TuneEpoch(0, actual_centres[1], 8192)]
    assert result["accepted_reports"] == 2
    assert result["rejected_reports"]["settling"] == 2
    assert frequencies[np.nanargmax(result["mean_power"])] == LO + 182 * BIN_HZ


def test_settling_measurement_rejects_a_transient_lock_and_handles_tick_wrap():
    ticks = [2**64 - 16, 0, 16, 32, 48, 64, 80]
    offsets = [-900, 5, -80, 100, 6, -4, 1]
    assert first_stable_tick(ticks, [LO + offset for offset in offsets], LO, 10, 3) == 48
    offsets[-1] = 50
    assert first_stable_tick(ticks, [LO + offset for offset in offsets], LO, 10, 3) is None


def test_settling_measurement_rejects_out_of_order_radio_ticks():
    with pytest.raises(ValueError, match="Radio ticks must advance"):
        first_stable_tick([16, 32, 8], [LO, LO, LO], LO, 10, 2)
