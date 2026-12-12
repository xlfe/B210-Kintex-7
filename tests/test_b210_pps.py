"""Exercise PPS selection, telemetry and the UHD readback client."""

import json
from pathlib import Path
import subprocess
import sys

import pytest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from b210_extension import read_pps_health
from pps_alignment import analyse


@pytest.mark.parametrize("bench", ("b210_pps_tb", "b210_pps_auto_tb"))
def test_pps_sources_in_rtl(tmp_path, bench):
    lib = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib"))
    sources = (
        "timing/b210_pps.v", "timing/pps_generator.v",
        "control/synchronizer.v", "control/synchronizer_impl.v",
        "control/setting_reg.v", "timing/timekeeper_legacy.v",
    )
    image = tmp_path / "pps"
    subprocess.run([
        "iverilog", "-g2012", "-s", bench, "-o", image,
        ROOT / f"tests/rtl/{bench}.sv", *(lib / path for path in sources),
    ], check=True)
    result = subprocess.run(["vvp", image], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "_PASS" in result.stdout
    if bench == "b210_pps_auto_tb":
        verify_auto_alignment(result.stdout, tmp_path)


def verify_auto_alignment(trace, output):
    """Associate the traced timekeeper readbacks with the simulated input edges."""
    edges = {0: [], 1: []}
    forwarded = {0: [], 1: []}
    for line in trace.splitlines():
        fields = line.split()
        if line.startswith("PPS_INPUT "):
            edges[int(fields[1])].append(int(fields[2]))
        elif line.startswith("PPS_OUTPUT "):
            forwarded[int(fields[1])].append((int(fields[2]), int(fields[3])))
        elif line.startswith("PPS_CAPTURE_END "):
            end = int(fields[1])

    for source, reference in edges.items():
        capture = {
            "start_ns": 0, "end_ns": end, "reference": "input",
            "edges_ns": {"input": reference, "selected": [time for time, _ in forwarded[source]]},
        }
        metrics = analyse(capture, 40)["channels"]["selected"]
        assert not metrics["ambiguous"]
        assert not metrics["outside_complete_windows_ns"]
        assert len(metrics["matched"]) == len(forwarded[source]) >= 2
        assert {row["offset_ns"] for row in metrics["matched"]} == {25}
        first_time, first_ticks = forwarded[source][0]
        assert all(ticks - first_ticks == (time - first_time) // 10
                   for time, ticks in forwarded[source])
        # Model one second per 100 simulated radio clocks. The reference and
        # timekeeper associations come from the testbench's tagged channels.
        associated = {row["reference_ns"] + row["offset_ns"]: row["reference_ns"]
                      for row in metrics["matched"]}
        capture["utc_readback"] = {
            "device_tick_rate_hz": 100,
            "observations": [
                {"reference_ns": associated[time], "utc_epoch_s": 1_800_000_000 + associated[time] // 1000,
                 "device_time_ticks": ticks}
                for time, ticks in forwarded[source]
            ],
        }
        result = analyse(capture, 40)
        assert len(result["utc_readback"]["observations"]) == len(forwarded[source])
        (output / f"pps-source-{source}.json").write_text(json.dumps({
            "simulation": capture, "measurements": result,
        }, indent=2) + "\n")



def test_health_retries_between_edge_and_age_reads():
    registers = Mock()
    registers.peek64.side_effect = [
        1, (1 << 32) | 0, (2 << 32) | 4, (2 << 32) | 123, (2 << 32) | 5,
        0, 0xFFFFFFFF, (5 << 32) | 123, (5 << 32) | 6,
    ]
    result = read_pps_health(registers, {"capabilities": "07"})
    assert result["active_source"] == "external"
    assert result["sources"]["gpsdo"] == {
        "edges": 2, "period_radio_clocks": 123, "age_radio_clocks": 5,
    }
    assert result["sources"]["external"]["period_radio_clocks"] is None
    assert result["sources"]["internal"]["age_radio_clocks"] == 6


def test_cli_changes_time_source_in_same_session(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    from b210_extension import main

    image = tmp_path / "f4b.bin"
    image.write_bytes(b"fixture")
    radio = Mock()
    registers = radio.get_user_settings_iface.return_value
    registers.peek64.side_effect = {
        8: 0x4232314B00010002, 16: 7, 24: 1, 40: 1,
        48: 0, 56: 0xFFFFFFFF, 64: 0, 72: 0xFFFFFFFF, 80: 0, 88: 0xFFFFFFFF,
    }.__getitem__
    monkeypatch.setitem(sys.modules, "uhd", SimpleNamespace(
        usrp=SimpleNamespace(MultiUSRP=Mock(return_value=radio)), __version__="test",
    ))
    monkeypatch.setattr(sys, "argv", [
        "b210_extension.py", "--serial", "fixture", "--fpga", str(image),
        "--expect-build-id", "0000000000000001", "--pps-health", "--time-source", "external",
    ])
    main()
    radio.set_time_source.assert_called_once_with("external")
    assert '"active_source": "external"' in capsys.readouterr().out


def test_automatic_control_checks_capability_and_readback():
    from b210_extension import set_pps_auto

    registers = Mock()
    with pytest.raises(ValueError, match="does not advertise"):
        set_pps_auto(registers, {"capabilities": "07"}, True)
    registers.poke32.assert_not_called()
    registers.peek64.return_value = 7
    set_pps_auto(registers, {"capabilities": "0f"}, True)
    registers.poke32.assert_called_once_with(36, 1)
    registers.peek64.assert_called_once_with(96)
    with pytest.raises(ValueError, match="readback"):
        set_pps_auto(registers, {"capabilities": "0f"}, False)
