"""Queue and verify capability lane settings through UHD user registers."""

from dataclasses import dataclass

PHASE = 61 * 4
PROFILE = 62 * 4
COMMAND = 63 * 4
SELECT = 64 * 4
BANK_STATUS = 29 * 8
BUILD_ID = 24
LANE_STATUS = 30 * 8
LANE_PHASE = 31 * 8
SIGNATURE = 0x43324C
MASK32 = (1 << 32) - 1
RADIO_RATE = 56_000_000
RATE_INDICES = {rate: index for index, rate in enumerate(
    (2_000_000, 1_000_000, 500_000, 250_000, 200_000, 100_000, 50_000, 25_000)
)}
MIXED_N8_SLOT_CEILINGS = (2_000_000, 250_000, 50_000, 50_000) * 2
MIXED_N8_BUILD_IDS = frozenset(
    [0xCA08000000000000 | build for build in range(1, 8)] + [0xCA0800000000FACE]
)


@dataclass(frozen=True)
class LaneState:
    lane: int
    epoch: int
    phase_word: int
    rate_index: int
    profile: int


def bank_status(registers):
    word = registers.peek64(BANK_STATUS)
    lanes = (word >> 33) & 63
    if word >> 40 != SIGNATURE or not 1 <= lanes <= 32:
        raise RuntimeError("FPGA does not expose the capability lane registers")
    return lanes, word & MASK32, bool(word & (1 << 32))


def read_lane(registers, lane):
    """Read applied settings. Serialise selection and writes per radio."""
    lanes, _, _ = bank_status(registers)
    if not 0 <= lane < lanes:
        raise ValueError("Lane is outside the active bank")
    registers.poke32(SELECT, lane)
    status = registers.peek64(LANE_STATUS)
    phase = registers.peek64(LANE_PHASE)
    if status >> 39 != lane or phase >> 32 != lane or registers.peek64(LANE_STATUS) != status:
        raise RuntimeError("Lane settings changed during readback")
    return LaneState(lane, status & MASK32, phase & MASK32,
                     (status >> 32) & 7, (status >> 35) & 15)


def submit(registers, lane, rate, offset_hz, profile=0):
    """Queue a change and return the expected applied state."""
    if profile not in (0, 1):
        raise ValueError("Choose lane filter profile 0 or 1")
    if not -RADIO_RATE / 2 <= offset_hz < RADIO_RATE / 2:
        raise ValueError("Tuning offset is outside the radio Nyquist band")
    lanes, pending, _ = bank_status(registers)
    if not 0 <= lane < lanes:
        raise ValueError(f"Lane {lane} is outside the active bank. Choose 0 to {lanes - 1}.")
    if registers.peek64(BUILD_ID) in MIXED_N8_BUILD_IDS:
        if lanes != len(MIXED_N8_SLOT_CEILINGS):
            raise RuntimeError("Mixed N=8 build ID does not match the active lane count")
        ceiling = MIXED_N8_SLOT_CEILINGS[lane]
        allowed = tuple(candidate for candidate in RATE_INDICES if 50_000 <= candidate <= ceiling)
        if rate not in allowed:
            rates = ", ".join(f"{candidate:,}" for candidate in allowed)
            raise ValueError(f"Mixed N=8 lane {lane} cannot use {rate} S/s. Choose {rates} S/s.")
    elif rate not in RATE_INDICES:
        raise ValueError(f"Unsupported lane rate {rate} S/s")
    if pending & (1 << lane):
        raise RuntimeError("Lane configuration is already pending")
    state = read_lane(registers, lane)
    _, pending, _ = bank_status(registers)
    if pending & (1 << lane):
        raise RuntimeError("Lane configuration is already pending")
    phase_word = round(-offset_hz * (1 << 32) / RADIO_RATE) & MASK32
    rate_index = RATE_INDICES[rate]
    for address, value in (
        (COMMAND, 0x80000000), (PHASE, phase_word),
        (PROFILE, rate_index | (profile << 3)), (COMMAND, lane),
    ):
        registers.poke32(address, value)
    if bank_status(registers)[2]:
        raise RuntimeError("FPGA rejected the lane configuration")
    return LaneState(lane, (state.epoch + 1) & MASK32, phase_word, rate_index, profile)


def applied(registers, expected):
    """Check the requested epoch and settings after pending clears."""
    _, pending, rejected = bank_status(registers)
    if rejected:
        raise RuntimeError("FPGA rejected a lane configuration")
    if pending & (1 << expected.lane):
        return False
    if read_lane(registers, expected.lane) != expected:
        raise RuntimeError("Applied lane state differs from the submitted configuration")
    return True
