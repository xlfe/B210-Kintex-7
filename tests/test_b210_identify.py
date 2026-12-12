import json
import subprocess
import sys

import numpy as np
import pytest

from test_b210_adsb import SCRIPTS, frame
from b210_identify import identify


def test_capture_confusion_matrix(tmp_path):
    # Gate at 15 dB pulse SNR: at least 95/100 known bursts detected
    # and zero unsupported bursts assigned the Mode S label.
    rng = np.random.default_rng(931)
    hex_frame = "8D40621D58C382D690C8AC2863A7"
    bits = np.unpackbits(np.frombuffer(bytes.fromhex(hex_frame), dtype=np.uint8))
    valid = frame(bits, 4)
    invalid = bits.copy()
    invalid[42] ^= 1
    rate = 8_000_000
    tone = np.exp(2j * np.pi * 500_000 / rate * np.arange(valid.size))
    fsk = np.exp(2j * np.pi * np.cumsum(np.repeat(
        rng.choice([-250_000, 250_000], valid.size // 4), 4)) / rate)
    cases = {"mode-s-extended-squitter": [valid],
             "unknown": [frame(invalid, 4), tone, fsk, np.zeros(valid.size)]}
    metadata = {
        "origin": "synthetic", "generator": "identification fixtures", "seed": 931,
        "channels": 1, "sample_rate_hz": rate, "format": "cf32",
        "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
        "discontinuities": [],
    }
    iq = tmp_path / "capture.iq"
    labels = list(cases)
    matrix = np.zeros((2, 2), dtype=int)
    for row, waveforms in enumerate(cases.values()):
        for trial in range(100):
            signal = np.r_[np.zeros(23), waveforms[trial % len(waveforms)], np.zeros(32)]
            noise = rng.normal(size=(signal.size, 2)) * 10 ** (-15 / 20) / np.sqrt(2)
            (np.column_stack((signal.real, signal.imag)) + noise).astype("<f4").tofile(iq)
            metadata["sample_count"] = signal.size
            prediction = identify(iq, metadata, 0, block_size=37)
            matrix[row, labels.index(prediction["classification"])] += 1
            for item in prediction["evidence"]:
                assert abs(item["first_input_sample_index"] - 23) <= 1
                assert item["frame_hex"] == hex_frame
    print("Rows actual, columns predicted, order Mode S then unknown:", matrix.tolist())
    assert matrix[0, 0] >= 95
    assert matrix[1, 0] == 0

    sidecar = tmp_path / "capture.json"
    sidecar.write_text(json.dumps(metadata))
    report = tmp_path / "report.json"
    subprocess.run([sys.executable, str(SCRIPTS / "b210_identify.py"),
                    str(iq), str(sidecar), str(report)], check=True)
    result = json.loads(report.read_text())
    assert result["classification"] == "unknown"
    assert result["capture_metadata"] == metadata


def test_dmr_and_p25_sync_identification_from_native_rate_iq(tmp_path):
    rng = np.random.default_rng(8115)
    cases = [
        ("dmr", "755FD7DF75F7", 648),
        ("p25-phase-1-c4fm", "5575F5FF77FF", 600),
        ("unknown", "755FD7DF75F6", 648),
    ]
    rate, period, offset, lead = 500000, 500000 / 4800, 200, 23
    for expected, word, deviation in cases:
        binary = f"{int(word, 16):048b}"
        sync = [int(binary[i:i + 2], 2) for i in range(0, len(binary), 2)]
        dibits = np.r_[rng.integers(0, 4, 40), sync, rng.integers(0, 4, 60)]
        tones = np.array([1, 3, -1, -3]) * deviation
        edges = lead + np.arange(dibits.size + 1) * period
        integrated = np.r_[0.0, np.cumsum(tones[dibits]) * period]
        n = np.arange(int(np.ceil(edges[-1])))
        signal = np.exp(2j * np.pi * (np.interp(n, edges, integrated) + offset * n) / rate)
        source = tmp_path / f"{expected}.iq"
        signal.astype("<c8").tofile(source)
        metadata = {
            "origin": "synthetic", "generator": "sync test", "seed": 8115,
            "channels": 1, "sample_count": signal.size, "sample_rate_hz": rate,
            "format": "cf32", "iq_order": "IQ", "byte_order": "little", "full_scale": 1,
            "discontinuities": [],
        }
        sidecar = tmp_path / "fsk.json"
        sidecar.write_text(json.dumps(metadata))
        output = tmp_path / f"{expected}.json"
        correction = (["--estimate-carrier-max-hz", "1000"] if expected == "dmr"
                      else ["--carrier-offset", str(offset)])
        subprocess.run([
            sys.executable, str(SCRIPTS / "b210_identify.py"), str(source), str(sidecar),
            str(output), "--fsk-sync", *correction,
        ], check=True)
        identified = json.loads(output.read_text())
        assert identified["classification"] == expected
        if expected == "unknown":
            assert not identified["evidence"]
        else:
            [item] = identified["evidence"]
            assert item["sync_hex"] == word
            assert item["carrier_offset_hz"] == pytest.approx(offset, abs=40)
            assert abs(item["first_input_sample_index"] - (lead + 40 * period + 1)) < 2


    # Both protocols are real, so a single label for the combined capture is ambiguous.
    dmr = np.fromfile(tmp_path / "dmr.iq", dtype="<c8")
    p25 = np.fromfile(tmp_path / "p25-phase-1-c4fm.iq", dtype="<c8")
    mixed = tmp_path / "mixed.iq"
    np.concatenate((dmr, p25)).tofile(mixed)
    metadata.update(sample_count=dmr.size + p25.size, discontinuities=[dmr.size])
    result = identify(mixed, metadata, 0, block_size=8192, fsk_sync=True, carrier_offset=offset)
    assert result["classification"] == "unknown"
    assert result["reason"] == "multiple-sync-families"
    assert [item["mode"] for item in result["evidence"]] == ["dmr", "p25-phase-1-c4fm"]
    assert result["evidence"][1]["first_input_sample_index"] == pytest.approx(
        dmr.size + lead + 40 * period + 1, abs=2
    )


def test_nxdn_requires_two_correctly_spaced_syncs(tmp_path):
    rng = np.random.default_rng(771)
    rate, lead = 500_000, 13
    sync = [3, 0, 3, 1, 3, 3, 1, 1, 2, 1]
    for baud, deviation in ((2400, 350), (4800, 700)):
        for spacing in (192, 193):
            period = rate / baud
            dibits = rng.integers(0, 4, size=460)
            dibits[20:30] = sync
            dibits[20 + spacing:30 + spacing] = sync
            tones = np.array([1, 3, -1, -3]) * deviation
            edges = lead + np.arange(dibits.size + 1) * period
            phase = np.r_[0.0, np.cumsum(tones[dibits]) * period]
            n = np.arange(int(np.ceil(edges[-1])))
            iq = np.exp(2j * np.pi * np.interp(n, edges, phase) / rate)
            path = tmp_path / "nxdn.iq"
            iq.astype("<c8").tofile(path)
            metadata = {
                "origin": "synthetic", "generator": "NXDN sync fixture", "seed": 771,
                "channels": 1, "sample_count": iq.size, "sample_rate_hz": rate,
                "format": "cf32", "iq_order": "IQ", "byte_order": "little",
                "full_scale": 1, "discontinuities": [],
            }
            result = identify(path, metadata, 0, fsk_sync=True)
            if spacing == 192:
                assert result["classification"] == f"nxdn-{baud * 2}"
                [item] = result["evidence"]
                assert item["symbol_rate"] == baud
                assert item["confirmation_spacing_symbols"] == 192
                assert item["first_input_sample_index"] == pytest.approx(lead + 20 * period + 1, abs=2)

                # A lost-sample boundary between the two syncs invalidates confirmation.
                metadata["discontinuities"] = [int(edges[100])]
                split = identify(path, metadata, 0, block_size=8192, fsk_sync=True)
                assert split["classification"] == "unknown"
                assert not split["evidence"]
            else:
                assert result["classification"] == "unknown"
                assert not result["evidence"]


def test_narrowband_confusion_matrix(tmp_path):
    # Require at least 19/20 correct per mode and no false labels at 20 dB.
    rng = np.random.default_rng(3851)
    profiles = {
        "dmr": (4800, 648, "755FD7DF75F7", 48),
        "p25-phase-1-c4fm": (4800, 600, "5575F5FF77FF", 48),
        "nxdn-4800": (2400, 350, "CDF59", 20),
        "nxdn-9600": (4800, 700, "CDF59", 20),
        "unknown": (4800, 648, "755FD7DF75F6", 48),
    }
    labels = list(profiles)
    matrix = np.zeros((len(labels), len(labels)), dtype=int)
    carrier_errors = []
    rate = 500_000
    path = tmp_path / "narrowband.iq"
    metadata = {
        "origin": "synthetic", "generator": "narrowband sync matrix", "seed": 3851,
        "channels": 1, "sample_rate_hz": rate, "format": "cf32", "iq_order": "IQ",
        "byte_order": "little", "full_scale": 1, "discontinuities": [],
    }
    for row, (baud, deviation, word, width) in enumerate(profiles.values()):
        sync = [(int(word, 16) >> shift) & 3 for shift in range(width - 2, -1, -2)]
        period = rate / baud
        for _ in range(20):
            dibits = rng.integers(0, 4, size=236)
            dibits[20:20 + len(sync)] = sync
            if width == 20:
                dibits[212:222] = sync
            edges = rng.uniform(0, period) + np.arange(dibits.size + 1) * period
            tones = np.array([1, 3, -1, -3]) * deviation
            phase = np.r_[0.0, np.cumsum(tones[dibits]) * period]
            n = np.arange(int(np.ceil(edges[-1])))
            carrier = rng.uniform(-300, 300)
            iq = np.exp(2j * np.pi * (np.interp(n, edges, phase) + carrier * n) / rate)
            noise = (rng.normal(size=n.size) + 1j * rng.normal(size=n.size)) / np.sqrt(200)
            (iq + noise).astype("<c8").tofile(path)
            metadata["sample_count"] = n.size
            result = identify(path, metadata, 0, fsk_sync=True, max_carrier_offset=500)
            matrix[row, labels.index(result["classification"])] += 1
            if result["classification"] == labels[row] and row < len(labels) - 1:
                carrier_errors.extend(abs(item["carrier_offset_hz"] - carrier)
                                      for item in result["evidence"])
    print(f"Maximum carrier estimation error: {max(carrier_errors):.3f} Hz")
    assert max(carrier_errors) <= 50
    print(f"Rows actual, columns predicted, order {labels}: {matrix.tolist()}")
    assert np.all(matrix.diagonal()[:-1] >= 19)
    assert matrix[-1, -1] == 20
    np.fill_diagonal(matrix, 0)
    assert not matrix[:, :-1].any()
