from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from b210_spectrum import CONTROL_OFFSET, TAG_OFFSET, SpectrumRadio, collect_reports
from spectrum_transport import ReportHeader, pack_report
from survey_reference import first_stable_tick, survey
from test_b210_spectrum_cli import Registers, Transport


def test_survey_through_real_c2a_packet_collector():
    registers = Registers()
    radio = SpectrumRadio(registers, {"capabilities": "4001"}, channel=0)
    rate = 56e6
    bin_hz = rate / 1024
    lo = 100e6
    requested = []
    transports = []

    def tune(requested_hz):
        step = len(requested)
        requested.append(requested_hz)
        actual_hz = lo + step * 256 * bin_hz
        tick = (step + 1) * 10000
        stable = first_stable_tick(
            [tick - 1024, tick, tick + 1024], [actual_hz + 200, actual_hz, actual_hz],
            actual_hz, 10, 2,
        )
        return actual_hz, stable

    def collect(tag):
        step = len(requested) - 1
        tick = (step + 1) * 10000
        bins = [1] * 1024
        bins[(182 - step * 256) % 1024] = 200
        packets = []
        for index, (report_tag, start, powers) in enumerate((
            ((tag - 1) % 2**32, tick, [10000] * 1024),
            (tag, tick - 1024, [10000] * 1024),
            (tag, tick, bins),
        )):
            header = ReportHeader(0, index, start, report_tag, 0, 0, 0)
            packets.extend(pack_report(header, index * 8, powers, powers))
        transport = Transport(packets)
        transports.append(transport)
        return collect_reports(transport, radio, tag, 2, 1)["reports"]

    frequencies = lo + np.arange(-400, 650) * bin_hz
    result = survey(lo - 20e6, lo + 40e6, rate, frequencies, tune, collect)
    assert result["accepted_reports"] == 2
    assert result["rejected_reports"]["settling"] == 2
    assert frequencies[np.nanargmax(result["peak_power"])] == lo + 182 * bin_hz
    assert registers.commands == [
        (CONTROL_OFFSET, 0), (TAG_OFFSET, 1), (CONTROL_OFFSET, 1), (CONTROL_OFFSET, 0),
        (CONTROL_OFFSET, 0), (TAG_OFFSET, 2), (CONTROL_OFFSET, 1), (CONTROL_OFFSET, 0),
    ]
    assert all(not transport.active for transport in transports)
    assert all(not transport.packets for transport in transports)


def test_capture_sweep_counts_only_settled_packets_and_replays(tmp_path):
    import json
    from types import SimpleNamespace

    from b210_survey import capture_sweep
    from replay_survey import replay

    registers = Registers()
    radio = SpectrumRadio(registers, {"capabilities": "4001"}, channel=0)
    rate = 56e6
    lo = 100e6
    measured = 2**64 - 2
    early = ReportHeader(0, 0, 2**64 - 1, 7, 0, 0, 0)
    stable = ReportHeader(0, 1, 1, 7, 0, 0, 0)
    transport = Transport([
        *pack_report(early, 0, [200] * 1024, [200] * 1024),
        *pack_report(stable, 8, [10] * 1024, [20] * 1024),
    ])
    device = SimpleNamespace(
        get_time_now=lambda: SimpleNamespace(to_ticks=lambda _: measured),
        set_rx_freq=lambda _request, _channel: SimpleNamespace(actual_rf_freq=lo),
        get_rx_freq=lambda _channel: lo,
    )
    metadata = {
        "serial": "test", "fpga_build_id": "1" * 16, "channel": 0,
        "sample_rate_hz": rate, "gain_db": 20, "bandwidth_hz": 40e6,
        "clock_source": "internal", "antenna": "RX2", "window": "periodic Hamming",
    }
    entries = capture_sweep(
        device, SimpleNamespace(TuneRequest=float), radio, transport, [lo],
        rate, 3, tmp_path, metadata, count=1, timeout=1, first_tag=7,
    )
    assert entries == [{"path": "tune-0000.json", "first_stable_tick": 1}]
    capture = json.loads((tmp_path / "tune-0000.json").read_text())
    assert capture["settling_reports"] == 1
    assert len(capture["reports"]) == 1
    assert not transport.active
    manifest = tmp_path / "sweep.json"
    manifest.write_text(json.dumps({
        "low_hz": lo - 1e6, "high_hz": lo + 1e6, "points": 3, "captures": entries,
    }))
    result = replay(manifest, tmp_path / "sweep.csv")
    assert result["mean_power"].tolist() == [10, 10, 10]
    assert result["peak_power"].tolist() == [20, 20, 20]
