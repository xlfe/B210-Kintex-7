from types import SimpleNamespace

import pytest

from scripts.clock_corrected_tune import tune_with_clock_measurement


class TuneRequest:
    def __init__(self, target, offset=0):
        self.target, self.offset = target, offset
        self.rf_freq_policy = self.dsp_freq_policy = "auto"


class Device:
    def __init__(self):
        self.calls = []
        self.rf = self.dsp = 0

    def _tune(self, direction, request, channel):
        self.calls.append((direction, request, channel))
        if request.rf_freq_policy == "manual":
            self.rf = round(request.rf_freq / 100) * 100
        elif request.rf_freq_policy == "auto":
            self.rf = request.target + request.offset
        if request.dsp_freq_policy == "manual":
            self.dsp = round(request.dsp_freq, 2)
        return SimpleNamespace(actual_rf_freq=self.rf, actual_dsp_freq=self.dsp)

    def set_rx_freq(self, request, channel):
        return self._tune("rx", request, channel)

    def set_tx_freq(self, request, channel):
        return self._tune("tx", request, channel)

    def get_rx_rate(self, channel):
        return 1e6

    get_tx_rate = get_rx_rate

    def get_master_clock_rate(self):
        return 32_000_000


TYPES = SimpleNamespace(TuneRequest=TuneRequest,
                        TuneRequestPolicy=SimpleNamespace(none="none", manual="manual"))


@pytest.mark.parametrize(("direction", "sign"), [("rx", 1), ("tx", -1)])
def test_independent_rf_dsp_scale_and_actual_lo_readback(direction, sign):
    device = Device()
    corrected = tune_with_clock_measurement(device, TYPES, direction, 1, 1.2e9, {
        "status": "ok",
        "estimates": {"reference": {"frequency_error_ppb": 180},
                      "radio": {"frequency_error_ppb": -60, "nominal_hz": 32_000_000}},
    }, lo_offset_hz=250_000)
    first, second = [request for _, request, _ in device.calls]
    assert first.dsp_freq_policy == second.rf_freq_policy == "none"
    assert sign * second.dsp_freq > 0
    assert abs(corrected["estimated_centre_error_hz"]) < 0.006
    assert corrected["estimated_sample_rate_hz"] == pytest.approx(999_999.94)
    assert corrected["correction_applied"]


def test_unhealthy_measurement_uses_the_default_tune_policy():
    device = Device()
    result = tune_with_clock_measurement(device, TYPES, "rx", 0, 100e6,
                                        {"status": "no_contiguous_healthy_window"})
    assert len(device.calls) == 1
    assert device.calls[0][1].rf_freq_policy == "auto"
    assert result["estimated_centre_hz"] is None
    assert not result["correction_applied"]
