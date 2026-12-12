"""Check vendor DDC/DUC strobe rates and complex mixing in XSim."""

import argparse
import math
import os
from pathlib import Path
import subprocess

import numpy as np

from offline_measure import fingerprint, save_json

ROOT = Path(__file__).resolve().parents[1]
DSP = next((ROOT / "fpga").glob("*.srcs/sources_1/imports/B210_Project_Firmwire/lib/dsp"))
CASES = {(rate, halfbands) for rate in (1, 7) for halfbands in (0, 1, 2)}


def bypass_amplitudes(rate):
    """Expected steady-state code magnitudes without the halfband stages."""
    cordic_gain = math.prod(math.sqrt(1 + 2.0 ** (-2 * stage)) for stage in range(20)) / 2
    rx_cic = rate**4
    tx_cic = rate**3
    # RX: CORDIC output slice /2, pre-scaler slice /32, then 65536/2**17.
    # TX: input sample left shift by two, then output scalar 512/2**9.
    rx = (2**20 / 128) * cordic_gain * rx_cic / (1 << (rx_cic - 1).bit_length())
    tx = (4 * math.hypot(4096, 2048)) * cordic_gain * tx_cic / (1 << (tx_cic - 1).bit_length())
    return rx, tx


def invoke(output, tool, options):
    launcher = ROOT / "scripts/vivado-sandbox"
    args = [] if tool == "vivado" else ["--tool", tool]
    log_path = output / f"{tool}-console.txt"
    with log_path.open("w") as log:
        result = subprocess.run(
            [launcher, *args, *options], cwd=output,
            stdout=log, stderr=subprocess.STDOUT,
        )
    if result.returncode:
        raise SystemExit(f"{tool} failed. See {log_path}")
    return log_path


def make_tone(path):
    phase = 2 * np.pi * np.arange(64) / 64
    i = np.rint(np.cos(phase) * 2**20).astype(int)
    q = np.rint(np.sin(phase) * 2**20).astype(int)
    path.write_text("".join(f"{a & 0xffffff:06x}{b & 0xffffff:06x}\n" for a, b in zip(i, q)))


def analyse_trace(path):
    trace = np.loadtxt(path, delimiter=",", skiprows=1, dtype=int)
    if set(map(tuple, trace[:, :2])) != CASES:
        raise ValueError("Trace does not contain all requested CIC and halfband combinations")
    metrics = []
    for rate, halfbands in sorted(CASES):
        rows = trace[(trace[:, 0] == rate) & (trace[:, 1] == halfbands)]
        if len(rows) != 1024 or not np.all(np.diff(rows[:, 2]) == 1):
            raise ValueError(f"Incomplete trace for rate {rate}, halfbands {halfbands}")
        expected_interval = rate << halfbands
        for strobe_col in (3, 6):
            strobes = rows[rows[:, strobe_col] == 1, 2]
            if len(strobes) < 2 or not np.all(np.diff(strobes) == expected_interval):
                raise ValueError(f"Invalid strobe cadence at rate {rate}, halfbands {halfbands}")
        rx = rows[rows[:, 3] == 1]
        received = rx[:, 4] + 1j * rx[:, 5]
        transmitted = rows[:, 7] + 1j * rows[:, 8]
        rx_mean = received.mean()
        rx_power = np.mean(np.abs(received) ** 2)
        spectrum = np.fft.fft(transmitted)
        power_bins = np.abs(spectrum) ** 2
        peak = np.argmax(power_bins)
        tx_frequency = np.fft.fftfreq(len(rows))[peak]
        if rx_power <= 0 or power_bins.sum() <= 0:
            raise ValueError(f"Missing signal at rate {rate}, halfbands {halfbands}")
        dc_fraction = float(abs(rx_mean) ** 2 / rx_power)
        tone_fraction = float(power_bins[peak] / power_bins.sum())
        if dc_fraction < 0.99 or tx_frequency != 1 / 64 or tone_fraction < 0.9:
            raise ValueError(f"Unexpected mixing response at rate {rate}, halfbands {halfbands}")
        tx_rms = float(np.sqrt(np.mean(np.abs(transmitted) ** 2)))
        measurement = {
            "cic_rate": rate, "enabled_halfbands": halfbands,
            "strobe_interval_cycles": expected_interval,
            "rx_dc_i": rx_mean.real, "rx_dc_q": rx_mean.imag,
            "rx_power_fraction_at_dc": dc_fraction,
            "tx_peak_cycles_per_clock": float(tx_frequency),
            "tx_peak_power_fraction": tone_fraction,
            "tx_rms_codes": tx_rms,
        }
        if not halfbands:
            expected_rx, expected_tx = bypass_amplitudes(rate)
            if not (math.isclose(abs(rx_mean), expected_rx, rel_tol=0.005)
                    and math.isclose(tx_rms, expected_tx, rel_tol=0.005)):
                raise ValueError(f"Bypass gain disagrees with the analytical model at rate {rate}")
            measurement.update(expected_rx_dc_magnitude_codes=expected_rx, expected_tx_rms_codes=expected_tx)
        metrics.append(measurement)
    return metrics


def compare_rx_modes(vendor_path, rne_path, *, require_r1_match=True):
    vendor = np.loadtxt(vendor_path, delimiter=",", skiprows=1, dtype=int)
    rne = np.loadtxt(rne_path, delimiter=",", skiprows=1, dtype=int)
    invariant_columns = (0, 1, 2, 3, 6, 7, 8)
    if not np.array_equal(vendor[:, invariant_columns], rne[:, invariant_columns]):
        raise ValueError("RX mode change affected strobe timing or TX output")
    results = []
    for rate, halfbands in sorted(CASES):
        mask = (vendor[:, 0] == rate) & (vendor[:, 1] == halfbands) & (vendor[:, 3] == 1)
        legacy, rounded = vendor[mask, 4:6], rne[mask, 4:6]
        delta = rounded - legacy
        if require_r1_match and rate == 1 and np.any(delta):
            raise ValueError("D1 changed R1 output with no discarded CIC bits")
        results.append({
            "cic_rate": rate,
            "enabled_halfbands": halfbands,
            "sample_count": len(delta),
            "changed_samples": int(np.count_nonzero(np.any(delta, axis=1))),
            "vendor_mean_iq_codes": legacy.mean(axis=0).tolist(),
            "rne_mean_iq_codes": rounded.mean(axis=0).tolist(),
            "delta_mean_iq_codes": delta.mean(axis=0).tolist(),
            "max_abs_delta_iq_codes": np.abs(delta).max(axis=0).tolist(),
        })
    return results


def compare_tx_modes(vendor_path, rne_path):
    vendor = np.loadtxt(vendor_path, delimiter=",", skiprows=1, dtype=int)
    rne = np.loadtxt(rne_path, delimiter=",", skiprows=1, dtype=int)
    if not np.array_equal(vendor[:, :7], rne[:, :7]):
        raise ValueError("D2 changed strobe timing or RX output")
    results = []
    for rate, halfbands in sorted(CASES):
        mask = (vendor[:, 0] == rate) & (vendor[:, 1] == halfbands)
        legacy, rounded = vendor[mask, 7:9], rne[mask, 7:9]
        delta = rounded - legacy
        if rate == 1 and np.any(delta):
            raise ValueError("D2 changed R1 output with no discarded CIC bits")
        legacy_power = np.mean(np.sum(legacy**2, axis=1))
        rounded_power = np.mean(np.sum(rounded**2, axis=1))
        # The radio keeps bits 23:8, then b200.v takes the top 12 bits.
        dac_delta = (rounded >> 12) - (legacy >> 12)
        results.append({
            "cic_rate": rate,
            "enabled_halfbands": halfbands,
            "sample_count": len(delta),
            "changed_samples": int(np.count_nonzero(np.any(delta, axis=1))),
            "delta_mean_iq_codes": delta.mean(axis=0).tolist(),
            "max_abs_delta_iq_codes": np.abs(delta).max(axis=0).tolist(),
            "rne_relative_power_db": 10 * math.log10(rounded_power / legacy_power),
            "changed_dac_samples": int(np.count_nonzero(np.any(dac_delta, axis=1))),
            "max_abs_delta_dac_iq_codes": np.abs(dac_delta).max(axis=0).tolist(),
        })
    return results


def compare_compensation(vendor_path, enabled_path):
    vendor = np.loadtxt(vendor_path, delimiter=",", skiprows=1, dtype=int)
    enabled = np.loadtxt(enabled_path, delimiter=",", skiprows=1, dtype=int)
    if not np.array_equal(vendor[:, [0, 1, 2, 6, 7, 8]], enabled[:, [0, 1, 2, 6, 7, 8]]):
        raise ValueError("Compensation changed the TX path or trace alignment")
    result = []
    for rate, halfbands in sorted(CASES):
        mask = (vendor[:, 0] == rate) & (vendor[:, 1] == halfbands)
        legacy, trial = vendor[mask], enabled[mask]
        if rate == 1:
            if not np.array_equal(legacy, trial):
                raise ValueError(f"R1 with {halfbands} halfbands did not bypass")
            delay = 0
        else:
            delay = 5
            if not np.array_equal(legacy[:-delay, 3], trial[delay:, 3]):
                raise ValueError(f"Compensation strobe delay changed at R{rate} HB{halfbands}")
        result.append({"cic_rate": rate, "enabled_halfbands": halfbands,
                       "valid_delay_clocks": delay})
    return result


def compare_wideband(vendor_path, enabled_path):
    vendor = np.loadtxt(vendor_path, delimiter=",", skiprows=1, dtype=int)
    enabled = np.loadtxt(enabled_path, delimiter=",", skiprows=1, dtype=int)
    if not np.array_equal(vendor[:, [0, 1, 2, 3, 6, 7, 8]], enabled[:, [0, 1, 2, 3, 6, 7, 8]]):
        raise ValueError("Wideband changed the steady-state cadence or TX path")
    full_rate = (vendor[:, 0] == 1) & (vendor[:, 1] == 0)
    if not np.array_equal(vendor[~full_rate], enabled[~full_rate]):
        raise ValueError("Wideband did not bypass at other rates")
    delta = np.abs(vendor[full_rate, 4:6] - enabled[full_rate, 4:6])
    # The common trace begins at cycle 64. Exclude the FIR start-up
    # interval here and retain the transient metric as separate evidence.
    transient = int(delta[:64].max())
    steady = int(delta[64:].max())
    if steady > 1:
        raise ValueError(f"Wideband altered steady-state DC by {steady} codes")
    return [{"maximum_full_rate_dc_delta_codes": steady, "bypassed_cases": 5,
             "maximum_startup_delta_codes": transient}]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for simulation output")
    parser.add_argument("--compare-rne", action="store_true", help="measure both RX CIC modes")
    parser.add_argument("--compare-tx-rne", action="store_true", help="measure both TX CIC modes")
    parser.add_argument("--compare-rx-cordic", action="store_true", help="measure both RX CORDIC modes")
    parser.add_argument("--compare-rx-prescale", action="store_true", help="measure both RX pre-scaler modes")
    parser.add_argument("--compare-rx-output", action="store_true", help="measure both RX output feedback modes")
    parser.add_argument("--compare-compensation", action="store_true", help="check the CIC compensation path")
    parser.add_argument("--compare-wideband", action="store_true", help="check the full-rate wideband path")
    args = parser.parse_args()
    if not os.environ.get("VIVADO_ROOT"):
        parser.error("Set VIVADO_ROOT to the installed Vivado release")
    output = args.output.resolve()
    output.mkdir()
    tcl = ROOT / "scripts/export-vendor-chains.tcl"
    bench = ROOT / "tests/rtl/vendor_chains_tb.sv"
    wrapper = ROOT / "tests/rtl/vendor_chains_dut.v"
    make_tone(output / "tone.hex")
    invoke(output, "vivado", ["-mode", "batch", "-source", tcl, "-tclargs", ROOT])
    radio = DSP.parent / "radio_200/radio_legacy.v"
    invoke(output, "xvlog", ["-sv", "vendor_chains_netlist.v", bench])
    invoke(output, "xelab", [
        "--timescale", "1ns/1ps", "-L", "unisims_ver", "vendor_chains_tb", "glbl", "-s", "chains",
    ])
    console = invoke(output, "xsim", ["chains", "-runall"])
    text = console.read_text(errors="replace")
    if "VENDOR_CHAINS_PASS" not in text:
        raise SystemExit(f"Simulation did not complete. See {console}")
    trace = output / "trace.csv"
    metrics = analyse_trace(trace)
    save_json(output / "measurements.json", {
        "evidence": "Synthesised isolated DDC/DUC functional simulation",
        "cases": metrics,
    })
    mode_artifacts = []
    comparisons = (
        (args.compare_wideband, "wideband", "wideband_rx", "trace-wideband.csv", compare_wideband),
        (args.compare_compensation, "compensation", "cic_compensation", "trace-cic-compensation.csv",
         compare_compensation),
        (args.compare_rne, "rx", "rx_cic_rne", "trace-rne.csv", compare_rx_modes),
        (args.compare_tx_rne, "tx", "tx_cic_rne", "trace-tx-rne.csv", compare_tx_modes),
        (args.compare_rx_cordic, "rx-cordic", "rx_cordic_rne", "trace-rx-cordic-rne.csv",
         lambda legacy, rne: compare_rx_modes(legacy, rne, require_r1_match=False)),
        (args.compare_rx_prescale, "rx-prescale", "rx_prescale_rne", "trace-rx-prescale-rne.csv",
         lambda legacy, rne: compare_rx_modes(legacy, rne, require_r1_match=False)),
        (args.compare_rx_output, "rx-output", "rx_output_rne", "trace-rx-output-rne.csv",
         lambda legacy, rne: compare_rx_modes(legacy, rne, require_r1_match=False)),
    )
    if any(enabled for enabled, *_ in comparisons):
        console.rename(output / "xsim-vendor-console.txt")
    for enabled, direction, plusarg, filename, compare in comparisons:
        if not enabled:
            continue
        rne_console = invoke(output, "xsim", ["chains", "-testplusarg", plusarg, "-runall"])
        if "VENDOR_CHAINS_PASS" not in rne_console.read_text(errors="replace"):
            raise SystemExit(f"{direction.upper()} RNE simulation did not complete. See {rne_console}")
        rne_console.rename(output / f"xsim-{direction}-rne-console.txt")
        rne_trace = output / filename
        analyse_trace(rne_trace)
        comparison_name = f"{direction}-cic" if direction in ("rx", "tx") else direction
        comparison = output / f"{comparison_name}-comparison.json"
        save_json(comparison, {
            "evidence": f"Assembled {comparison_name.upper()} IQ for the same tone in both modes",
            "cases": compare(trace, rne_trace),
        })
        mode_artifacts.extend((rne_trace, comparison))
    files = [
        tcl, bench, wrapper, radio, Path(__file__),
        *sorted(DSP.glob("*.v")), DSP / "cic_compensation.mem", DSP.parent / "control/setting_reg.v",
        *(ROOT / "fpga/top/b200/coregen_dsp" / f"{name}.{ext}"
          for name in ("hbdec1", "hbdec2") for ext in ("v", "edif")),
        output / "tone.hex", output / "vendor_chains_netlist.v", trace, *mode_artifacts,
    ]
    save_json(output / "manifest.json", {
        "inputs_and_artefacts": [fingerprint(file) for file in files],
        "simulator": [line.strip(" *") for line in text.splitlines()
                      if "xsim v" in line or "SW Build " in line],
    })
    print(f"Verified {len(metrics)} DDC/DUC cases. See {output / 'measurements.json'}")


if __name__ == "__main__":
    main()
