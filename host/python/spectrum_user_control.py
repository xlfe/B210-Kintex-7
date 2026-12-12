"""Stage capability spectrum settings through a UHD user-register interface."""

from dataclasses import dataclass
from warnings import warn

PROFILE = 56 * 4
PERIOD = 57 * 4
MEAN_OFFSET = 58 * 4
PEAK_OFFSET = 59 * 4
COMMAND = 60 * 4
STATUS = 28 * 8
STATUS_SIGNATURE = 0x433244


@dataclass(frozen=True)
class SpectrumStatus:
    epoch: int
    pending: bool
    rejected: bool


@dataclass(frozen=True)
class SpectrumProfile:
    bins: int
    zoom: int
    averages: int
    period_ticks: int
    hann: bool
    bits: int
    peak: bool
    mean_offset: int
    peak_offset: int

    def words(self):
        if self.bins not in (512, 1024, 2048, 4096) or self.zoom not in (1, 2, 4, 8):
            raise ValueError("Unsupported FFT length or zoom")
        if self.bits not in (8, 16) or not 1 <= self.averages <= 65535:
            raise ValueError("Unsupported code width or averaging count")
        if not self.bins * self.zoom * self.averages <= self.period_ticks < 2**32:
            raise ValueError("Acquisition does not fit in the requested period")
        if not all(-(1 << 25) <= offset < (1 << 25) for offset in (self.mean_offset, self.peak_offset)):
            raise ValueError("Calibration offset is outside signed Q16 width")
        format_word = (self.bins.bit_length() - 10) | ((self.zoom.bit_length() - 1) << 2)
        format_word |= (self.averages << 4) | (self.hann << 20) | ((self.bits == 16) << 21) | (self.peak << 22)
        return format_word, self.period_ticks, self.mean_offset & 0xffffffff, self.peak_offset & 0xffffffff


WORKSTATION_PROFILE = SpectrumProfile(
    bins=4096, zoom=1, averages=16, period_ticks=2_240_000, hann=True,
    bits=16, peak=False, mean_offset=7_102_189, peak_offset=6_313_057,
)


def read_status(registers):
    word = registers.peek64(STATUS)
    if word >> 40 != STATUS_SIGNATURE:
        raise RuntimeError("FPGA does not expose the capability spectrum settings")
    return SpectrumStatus(word & 0xffffffff, bool(word & (1 << 32)), bool(word & (1 << 33)))


def submit(registers, profile):
    """Queue a profile and return its expected epoch after the next frame boundary."""
    words = profile.words()
    if profile != WORKSTATION_PROFILE:
        warn(
            "Spectrum profile is outside the qualified workstation envelope: "
            "use 4096 bins, zoom 1, 16 averages, 2240000 ticks at 56 MHz "
            "(25 reports/s), Hann, 16-bit values, peak hold off and the release offsets.",
            UserWarning,
            stacklevel=2,
        )
    status = read_status(registers)
    if status.pending:
        raise RuntimeError("Spectrum settings are already pending")
    registers.poke32(COMMAND, 4)
    for address, value in zip((PROFILE, PERIOD, MEAN_OFFSET, PEAK_OFFSET), words, strict=True):
        registers.poke32(address, value)
    registers.poke32(COMMAND, 1)
    return (status.epoch + 1) & 0xffffffff


def reset_peak(registers):
    read_status(registers)
    registers.poke32(COMMAND, 2)
