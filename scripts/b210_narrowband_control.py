"""Configure one C2c receive channel through the radio user registers."""

from narrowband_reference import DECIMATIONS, PHASE_MODULUS, Receiver

NARROWBAND_CAPABILITY = 1 << 15


def configure_receiver(registers, identity, receiver, offset_hz, decimation, epoch,
                       *, enable=True, phase_seed=0):
    if not int(identity["capabilities"], 16) & NARROWBAND_CAPABILITY:
        raise ValueError("Image does not advertise narrowband receivers")
    if type(receiver) is not int or not 0 <= receiver < 8:
        raise ValueError("Receiver must be an integer from zero to seven")
    if any(type(value) is not int or not 0 <= value < PHASE_MODULUS for value in (epoch, phase_seed)):
        raise ValueError("Epoch and phase seed must be unsigned 32-bit integers")
    channel = Receiver(offset_hz, decimation)
    if abs(channel.phase_step) > PHASE_MODULUS // 2 - ((PHASE_MODULUS // 2 + decimation - 1) // decimation):
        raise ValueError("Quantised receive channel exceeds the radio span")
    base = 256 + 16 * receiver
    mode = (DECIMATIONS.index(decimation) << 1) | int(enable)
    step = channel.phase_step % PHASE_MODULUS
    for index, value in enumerate((step, phase_seed, epoch, mode)):
        registers.poke32(base + 4 * index, value)
    if registers.peek64(base) != (epoch << 32) | step or registers.peek64(base + 8) & 0xffffffff != mode:
        raise RuntimeError("Narrowband receiver settings did not latch")
    return channel
