"""Plot one C2a spectrum report at the pre-DDC RF centre frequency."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from spectrum_reference import ADC_BITS, SAMPLE_SHIFT, COEFF_FRACTION_BITS, SpectrumFFT


def frequency_and_dbfs(report, sample_rate, centre_hz):
    if not np.isfinite(sample_rate) or sample_rate <= 0 or not np.isfinite(centre_hz):
        raise ValueError("Invalid sample rate or RF centre frequency")
    mean = np.asarray(report["mean_power"], dtype=float)
    peak = np.asarray(report["peak_power"], dtype=float)
    if (mean.ndim != 1 or peak.shape != mean.shape
            or not np.all(np.isfinite(mean) & np.isfinite(peak))
            or np.any(mean < 0) or np.any(peak < mean)):
        raise ValueError("Invalid mean or peak spectrum bins")
    bins = mean.size
    window = SpectrumFFT(bins).window
    coherent_gain = sum(window) / (bins << COEFF_FRACTION_BITS)
    reference = (1 << (ADC_BITS - 1 + SAMPLE_SHIFT)) * coherent_gain
    frequency = centre_hz + np.fft.fftshift(np.fft.fftfreq(bins, 1 / sample_rate))
    mean_dbfs = 10 * np.log10(np.maximum(np.fft.fftshift(mean) / reference**2, 1e-16))
    peak_dbfs = 10 * np.log10(np.maximum(np.fft.fftshift(peak) / reference**2, 1e-16))
    return frequency, mean_dbfs, peak_dbfs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="JSON written by b210_spectrum.py")
    parser.add_argument("output", type=Path, help="new PNG path")
    parser.add_argument("--report", type=int, default=-1, help="report index, default last")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output file already exists")
    captured = json.loads(args.capture.read_text())
    frequency, mean, peak = frequency_and_dbfs(
        captured["reports"][args.report], captured["sample_rate_hz"], captured["centre_frequency_hz"],
    )
    figure, axis = plt.subplots(figsize=(9, 4.5), layout="constrained")
    axis.plot(frequency / 1e6, mean, label="Mean")
    axis.plot(frequency / 1e6, peak, label="Peak hold", alpha=0.75)
    axis.set(xlabel="RF frequency (MHz)", ylabel="Power per bin (dBFS)")
    axis.grid(alpha=0.2)
    axis.legend()
    figure.savefig(args.output, dpi=160)
    plt.close(figure)


if __name__ == "__main__":
    main()
