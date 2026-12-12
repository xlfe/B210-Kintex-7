"""Opt-in C1b RF and DSP tuning from a live C1a observation."""

import math


def tune_with_clock_measurement(device, types, direction, channel, frequency_hz,
                                measurement=None, *, lo_offset_hz=0.0):
    """Tune a stopped radio and return nominal and estimated physical values.

    Supply a fresh C1a measurement made on this device with its current
    clock source and master clock. An unavailable measurement leaves the
    standard UHD tuning policy in effect for this call.
    """
    if direction not in ("rx", "tx"):
        raise ValueError("direction must be rx or tx")
    if not math.isfinite(frequency_hz) or frequency_hz <= 0 or not math.isfinite(lo_offset_hz):
        raise ValueError("invalid frequency or LO offset")
    if frequency_hz + lo_offset_hz <= 0:
        raise ValueError("requested LO frequency must be positive")
    tune = device.set_rx_freq if direction == "rx" else device.set_tx_freq
    get_rate = device.get_rx_rate if direction == "rx" else device.get_tx_rate
    # UHD multi_usrp defines centre = RF - DSP on RX and RF + DSP on TX.
    sign = 1 if direction == "rx" else -1
    corrected = bool(measurement and measurement["status"] == "ok")
    rf_scale = radio_scale = 1.0
    if corrected:
        estimates = measurement["estimates"]
        if estimates["radio"]["nominal_hz"] != device.get_master_clock_rate():
            raise ValueError("clock measurement uses a different nominal master clock")
        rf_scale = 1 + estimates["reference"]["frequency_error_ppb"] * 1e-9
        radio_scale = 1 + estimates["radio"]["frequency_error_ppb"] * 1e-9
        if not all(math.isfinite(scale) and scale > 0 for scale in (rf_scale, radio_scale)):
            raise ValueError("invalid clock error in measurement")

        rf = types.TuneRequest(frequency_hz)
        rf.rf_freq_policy = types.TuneRequestPolicy.manual
        rf.rf_freq = (frequency_hz + lo_offset_hz) / rf_scale
        rf.dsp_freq_policy = types.TuneRequestPolicy.none
        rf_result = tune(rf, channel)

        dsp = types.TuneRequest(frequency_hz)
        dsp.rf_freq_policy = types.TuneRequestPolicy.none
        dsp.dsp_freq_policy = types.TuneRequestPolicy.manual
        dsp.dsp_freq = sign * (rf_result.actual_rf_freq * rf_scale - frequency_hz) / radio_scale
        result = tune(dsp, channel)
    else:
        request = (types.TuneRequest(frequency_hz, lo_offset_hz) if lo_offset_hz
                   else types.TuneRequest(frequency_hz))
        result = tune(request, channel)

    nominal_rate = get_rate(channel)
    nominal_centre = result.actual_rf_freq - sign * result.actual_dsp_freq
    physical_centre = result.actual_rf_freq * rf_scale - sign * result.actual_dsp_freq * radio_scale
    return {
        "correction_applied": corrected,
        "requested_centre_hz": frequency_hz,
        "nominal_rf_hz": result.actual_rf_freq,
        "nominal_dsp_hz": result.actual_dsp_freq,
        "nominal_centre_hz": nominal_centre,
        "nominal_sample_rate_hz": nominal_rate,
        "estimated_centre_hz": physical_centre if corrected else None,
        "estimated_centre_error_hz": physical_centre - frequency_hz if corrected else None,
        "estimated_sample_rate_hz": nominal_rate * radio_scale if corrected else None,
    }
