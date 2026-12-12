from pathlib import Path
import sys

import numpy as np
import pytest
from scipy.signal import freqz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from narrowband_reference import COEFFICIENT_SCALE, DECIMATIONS, RADIO_RATE, Receiver, channelise, coefficients


@pytest.mark.parametrize("decimation", DECIMATIONS)
def test_quantised_filter_response_and_dc_gain(decimation):
    taps = coefficients(decimation)
    assert (taps == taps[::-1]).all() and taps.sum() == COEFFICIENT_SCALE
    hz, response = freqz(taps / COEFFICIENT_SCALE, worN=65536, fs=RADIO_RATE)
    magnitude = abs(response)
    rate = RADIO_RATE / decimation
    assert np.max(np.abs(20 * np.log10(magnitude[hz <= 0.18 * rate]))) < 0.05
    assert 20 * np.log10(magnitude[hz >= 0.50 * rate].max()) < -65


def make_iq(tones, count=64000):
    time = np.arange(count) / RADIO_RATE
    signal = sum(amplitude * np.exp(2j * np.pi * hz * time) for hz, amplitude in tones)
    return np.rint(np.column_stack((signal.real, signal.imag))).astype(np.int16)


def test_eight_receivers_keep_other_channels_unchanged_when_retuned():
    tuned = [Receiver(hz, 56) for hz in range(-14_000_000, 14_000_001, 4_000_000)]
    iq = make_iq([(r.offset_hz + 50_000, 150) for r in tuned])
    base = channelise(iq, tuned)
    changed = channelise(iq, [Receiver(-13_000_000, 28), *tuned[1:]])
    assert len(base) == 8
    for selected, original, retuned in zip(tuned[1:], base[1:], changed[1:], strict=True):
        assert np.array_equal(original["samples"], retuned["samples"])
        ratio = original["samples"][1:] * original["samples"][:-1].conj()
        frequency = np.angle(ratio.mean()) * selected.output_rate / (2 * np.pi)
        assert frequency == pytest.approx(50_000, abs=20)
        assert np.sqrt(np.mean(abs(original["samples"])**2)) == pytest.approx(150, abs=1)
    assert np.max(np.abs(changed[0]["samples"])) <= 2


def test_aperture_timestamp_wrap_and_stopband_alias():
    receiver = Receiver(0, 56)
    iq = make_iq([(50_000, 700), (800_000, 700)])
    start = 2**64 - 100
    result, = channelise(iq, [receiver], first_radio_tick=start)
    delay = result["group_delay_radio_ticks"]
    ticks = result["ticks"]
    assert int(ticks[0]) == (start + delay) % 2**64
    assert np.all(np.diff(ticks) == receiver.decimation)

    time = np.arange(len(ticks)) / receiver.output_rate
    power = lambda hz: abs(np.mean(result["samples"] * np.exp(-2j * np.pi * hz * time)))
    assert power(50_000) == pytest.approx(700, abs=1)
    assert power(-200_000) < 2


def test_mixer_rtl_matches_quantised_nco_across_tuning_and_tick_wrap(tmp_path):
    import math
    import subprocess

    from narrowband_coefficients import write_sine
    from narrowband_reference import MIXER_SCALE, PHASE_MODULUS

    root = Path(__file__).resolve().parents[1]
    dsp = next((root / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/dsp"))
    memory = tmp_path / "narrowband_sine.mem"
    write_sine(memory)
    assert memory.read_bytes() == (dsp / memory.name).read_bytes()
    expected, stimulus = [], []
    phase = 0
    tuning = [(0x40000000, 0x10000000), (0x80000000, -0x17345678), (0xfff00000, 0x00251000)]
    for cycle in range(90):
        seed, step = tuning[cycle // 30]
        load = cycle % 30 == 0
        if load:
            phase = seed
        tick = (2**64 - 10 + cycle) % 2**64
        i, q = (-2048, 2047) if cycle % 2 else (128, -731)
        valid = cycle % 7 != 3
        stimulus.append(f"{tick:x} {i} {q} {step % PHASE_MODULUS:x} {int(load)} {seed:x} {int(valid)}\n")
        angle = (phase >> 20) * math.tau / 4096
        s = round(MIXER_SCALE * math.sin(angle))
        c = round(MIXER_SCALE * math.cos(angle))
        if valid:
            expected.append((cycle + 2, tick, i * c + q * s, q * c - i * s))
        phase = (phase + step) % PHASE_MODULUS
    (tmp_path / "mixer_input.txt").write_text("".join(stimulus))

    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_mixer_tb", "-o", "mixer",
        root / "tests/rtl/b210_narrowband_mixer_tb.sv", dsp / "b210_narrowband_mixer.v",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "mixer"], cwd=tmp_path, check=True, capture_output=True, text=True)
    rows = [line.split() for line in result.stdout.splitlines() if not line.startswith(str(root))]
    actual = [(int(cycle), int(tick, 16), int(i), int(q)) for cycle, tick, i, q in rows]
    assert actual == expected


def test_folded_fir_mac_matches_full_dot_product_at_all_rates(tmp_path):
    from fractions import Fraction
    import subprocess

    from narrowband_reference import MIXER_SCALE

    def pack(values, width):
        return sum((int(value) % 2**width) << (index * width)
                   for index, value in enumerate(values))

    def rounded(value):
        code = round(Fraction(value, COEFFICIENT_SCALE * MIXER_SCALE))
        return min(32767, max(-32768, code))

    def line(tick, valid, first, last, a, b, taps, centre, centre_tap):
        words = (
            tick, valid, first, last, pack(a[:, 0], 32), pack(a[:, 1], 32),
            pack(b[:, 0], 32), pack(b[:, 1], 32), pack(taps, 23),
            int(centre[0]) % 2**32, int(centre[1]) % 2**32, int(centre_tap) % 2**23,
        )
        return " ".join(format(word, "x") for word in words) + "\n"

    random = np.random.default_rng(9252)
    expected = []
    stimulus = []
    for index, decimation in enumerate(DECIMATIONS):
        taps = coefficients(decimation)
        delay = (len(taps) - 1) // 2
        iq = random.integers(-2048 * MIXER_SCALE, 2048 * MIXER_SCALE, size=(len(taps), 2))
        tick = (2**64 - 1 + index) % 2**64
        dot = [sum(int(code) * int(tap) for code, tap in zip(iq[:, axis], taps, strict=True))
               for axis in (0, 1)]
        expected.append((tick, *map(rounded, dot)))
        for group in range(decimation):
            start = group * 8
            end = start + 8
            stimulus.append(line(
                tick, 1, int(group == 0), int(group == decimation - 1),
                iq[start:end], iq[::-1][start:end], taps[start:end],
                iq[delay] if group == 0 else (0, 0), taps[delay] if group == 0 else 0,
            ))
            if group == 5:
                stimulus.append(line(tick, 0, 1, 1, iq[:8], iq[-8:], taps[:8], iq[delay], taps[delay]))

    zeros = np.zeros((8, 2), dtype=int)
    for tick, centre, expected_pair in (
        (3, (3 * MIXER_SCALE, -3 * MIXER_SCALE), (2, -2)),
        (4, (5 * MIXER_SCALE, -5 * MIXER_SCALE), (2, -2)),
    ):
        stimulus.append(line(tick, 1, 1, 1, zeros, zeros, zeros[:, 0], centre, 2**21))
        expected.append((tick, *expected_pair))
    large = np.tile([2**31 - 1, -2**31], (8, 1))
    stimulus.append(line(5, 1, 1, 1, large, large, [2**21] * 8, (0, 0), 0))
    expected.append((5, 32767, -32768))

    root = Path(__file__).resolve().parents[1]
    dsp = next((root / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/dsp"))
    (tmp_path / "fir_input.txt").write_text("".join(stimulus))
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_fir_mac_tb", "-o", "fir",
        root / "tests/rtl/b210_narrowband_fir_mac_tb.sv", dsp / "b210_narrowband_fir_mac.v",
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "fir"], cwd=tmp_path, check=True, capture_output=True, text=True)
    rows = [line.split()[1:] for line in result.stdout.splitlines() if line.startswith("FIR ")]
    assert [(int(tick, 16), int(i), int(q)) for tick, i, q in rows] == expected


def test_banked_history_and_mixer_match_contiguous_reference(tmp_path):
    import subprocess

    from narrowband_coefficients import write_fir, write_sine
    from narrowband_reference import PHASE_MODULUS

    root = Path(__file__).resolve().parents[1]
    dsp = next((root / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/dsp"))
    for name, generate in (("narrowband_sine.mem", write_sine), ("narrowband_fir.mem", write_fir)):
        memory = tmp_path / name
        generate(memory)
        assert memory.read_bytes() == (dsp / name).read_bytes()

    expected, stimulus = [], []
    tick_mask = 2**64 - 1
    first_tick = 2**64 - 624
    for rate_select, (decimation, offset) in enumerate(zip(DECIMATIONS, (2e6, -4e6, 5e6), strict=True)):
        receiver = Receiver(offset, decimation)
        step = receiver.phase_step % PHASE_MODULUS
        seed = first_tick * step % PHASE_MODULUS
        count = decimation * 42
        iq = make_iq([(offset + 50_000, 700), (offset + receiver.output_rate * 0.8, 800)], count)
        reference, = channelise(iq, [receiver], first_radio_tick=first_tick)
        expected.extend((int(tick), int(code.real), int(code.imag))
                        for tick, code in zip(reference["ticks"], reference["samples"], strict=True))
        for n, (i, q) in enumerate(iq):
            tick = (first_tick + n) & tick_mask
            stimulus.append(f"{tick:x} {i} {q} {step:x} {int(n == 0)} {seed:x} 1 {rate_select:x}\n")
        stimulus.extend([f"0 0 0 0 0 0 0 {rate_select:x}\n"] * 10)
        first_tick = (first_tick + count + 10) & tick_mask

    (tmp_path / "history_input.txt").write_text("".join(stimulus))
    sources = [dsp / f"b210_narrowband_{name}.v" for name in ("mixer", "history", "fir_mac")]
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_history_tb", "-o", "history",
        root / "tests/rtl/b210_narrowband_history_tb.sv", *sources,
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "history"], cwd=tmp_path, check=True, capture_output=True, text=True)
    rows = [line.split()[1:] for line in result.stdout.splitlines() if line.startswith("FIR ")]
    assert [(int(tick, 16), int(i), int(q)) for tick, i, q in rows] == expected


def test_eight_rtl_receivers_keep_seven_channels_unchanged_on_retune(tmp_path):
    import subprocess

    from narrowband_coefficients import write_fir, write_sine
    from narrowband_reference import PHASE_MODULUS

    root = Path(__file__).resolve().parents[1]
    dsp = next((root / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/dsp"))
    write_sine(tmp_path / "narrowband_sine.mem")
    write_fir(tmp_path / "narrowband_fir.mem")

    def pack(values, width):
        return sum((int(value) % 2**width) << (index * width)
                   for index, value in enumerate(values))

    def configuration(receivers, tick, labels):
        steps = [receiver.phase_step for receiver in receivers]
        return (
            pack([DECIMATIONS.index(receiver.decimation) for receiver in receivers], 2),
            pack(steps, 32),
            pack([tick * step % PHASE_MODULUS for step in steps], 32),
            pack(labels, 32),
        )

    receivers = [Receiver(offset, DECIMATIONS[channel % 3])
                 for channel, offset in enumerate(range(-14_000_000, 14_000_001, 4_000_000))]
    changed = Receiver(-13e6, 56)
    first_tick = 1200
    retune = 2240
    iq = make_iq([(r.offset_hz + 50_000, 120) for r in receivers] + [(-12_960_000, 250)], 6160)
    initial_labels = list(range(1, 9))
    config = configuration(receivers, first_tick, initial_labels)
    changed_config = configuration([changed, *receivers[1:]], first_tick + retune, [9, *initial_labels[1:]])
    words = " ".join(f"{word:x}" for word in config)
    stimulus = [f"0 0 0 0 ff ff {words}\n"]
    for index, (i, q) in enumerate(iq):
        apply = index == retune - 1
        words = " ".join(f"{word:x}" for word in (changed_config if apply else config))
        stimulus.append(f"{first_tick+index:x} {i} {q} 1 {int(apply):x} ff {words}\n")
    (tmp_path / "receiver_input.txt").write_text("".join(stimulus))

    sources = [dsp / f"b210_narrowband_{name}.v" for name in ("mixer", "history", "fir_mac", "receivers")]
    subprocess.run([
        "iverilog", "-g2012", "-s", "b210_narrowband_receivers_tb", "-o", "receivers",
        root / "tests/rtl/b210_narrowband_receivers_tb.sv", *sources,
    ], cwd=tmp_path, check=True)
    result = subprocess.run(["vvp", "receivers"], cwd=tmp_path, check=True, capture_output=True, text=True)
    actual = {}
    for line in result.stdout.splitlines():
        if line.startswith("CHAN "):
            _, channel, label, tick, i, q = line.split()
            actual.setdefault((int(channel), int(label, 16)), []).append((int(tick, 16), int(i), int(q)))

    def codes(output):
        return [(int(tick), int(sample.real), int(sample.imag))
                for tick, sample in zip(output["ticks"], output["samples"], strict=True)]

    for channel, output in enumerate(channelise(iq, receivers, first_radio_tick=first_tick)):
        expected = codes(output)
        observed = actual[(channel, initial_labels[channel])]
        if channel == 0:
            assert observed and observed == expected[:len(observed)]
        else:
            assert observed == expected
    expected_changed, = channelise(iq[retune:], [changed], first_radio_tick=first_tick + retune)
    assert actual[(0, 9)] == codes(expected_changed)
