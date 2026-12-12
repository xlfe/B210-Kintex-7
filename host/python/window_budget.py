"""Estimate framing and IQ storage for a full mixed-rate lane window."""
import math

MASTER_CLOCK = 56_000_000
WINDOW_TICKS = 4480
WINDOW_SECONDS = WINDOW_TICKS / MASTER_CLOCK
FRAME_LIMIT = 8176
WRAPPER = 16
HEADER = 32
LANE_DESCRIPTOR = 24


def lane_samples(start_tick, decimation, first_tick=0):
    """Count timestamps in the half-open window on a lane's fixed tick grid."""
    if decimation <= 0:
        raise ValueError("Decimation must be positive")
    left = max(0, -((first_tick - start_tick) // decimation))
    right = max(0, -((first_tick - start_tick - WINDOW_TICKS) // decimation))
    return right - left


def part_lengths(samples):
    """Split on lane boundaries and omit lanes with no samples."""
    parts = []
    size = WRAPPER + HEADER
    for count in samples:
        if count < 0 or WRAPPER + HEADER + LANE_DESCRIPTOR + 4 * count > FRAME_LIMIT:
            raise ValueError("Lane cannot fit in a frame")
        if not count:
            continue
        lane_bytes = LANE_DESCRIPTOR + 4 * count
        if size + lane_bytes > FRAME_LIMIT:
            parts.append((size + 7) & ~7)
            size = WRAPPER + HEADER
        size += lane_bytes
    if size > WRAPPER + HEADER:
        parts.append((size + 7) & ~7)
    return parts


def storage_bits(decimations, pause_seconds):
    windows = 2 + math.ceil(pause_seconds / WINDOW_SECONDS)
    # A lane's fixed sample grid continues across windows, including sparse ones.
    return sum(math.ceil(windows * WINDOW_TICKS / d) * 32 for d in decimations)


def packed_window_budget(decimations, pause_seconds):
    """Lower bound for slots with implicit lane IDs and prefix-sum IQ offsets."""
    decimations = tuple(decimations)
    if (not 1 <= len(decimations) <= 32 or any(d < 18 for d in decimations)
            or not math.isfinite(pause_seconds) or pause_seconds < 0):
        raise ValueError("Unsupported lane count, sample count or pause")
    windows = 2 + math.ceil(pause_seconds / WINDOW_SECONDS)
    # Sequence, epoch, timestamp offset, drops, count, flags per lane.
    # The window supplies its absolute timestamp and cohort mask once.
    metadata_bits = windows * (96 + 125 * len(decimations))
    payload_bits = windows * sum(math.ceil(WINDOW_TICKS / d) for d in decimations) * 32
    return windows, payload_bits, metadata_bits


def serial_bram36_tiles(windows, lanes, payload_bits):
    """Tile two serial stores using 7 Series RAMB36E1 configurations."""
    # One 128-bit record per lane and one per window header. Store each
    # record as two 64-bit words in 512 x 72 simple dual-port RAM.
    metadata_words = windows * (lanes + 1) * 2
    # One signed SC16 IQ pair per word in 1024 x 36 simple dual-port RAM.
    iq_words = payload_bits // 32
    return math.ceil(iq_words / 1024), math.ceil(metadata_words / 512)


if __name__ == "__main__":
    profiles = {
        "wide": [28] * 8,
        "mixed": [28] * 2 + [224] * 2 + [1120] * 4,
        "broadcast": [224] * 16,
        "voice": [2240] * 24,
    }
    tile_bits = 36_864
    for name, decimations in profiles.items():
        windows, payload, metadata = packed_window_budget(decimations, .00561)
        iq_tiles, metadata_tiles = serial_bram36_tiles(windows, len(decimations), payload)
        print(f"{name}: {windows} windows, IQ {payload:,} bits, metadata {metadata:,} bits, "
              f"{(payload + metadata) / tile_bits:.2f} ideal tiles, "
              f"{math.ceil(payload / tile_bits) + math.ceil(metadata / tile_bits)} ideal separate tiles, "
              f"{iq_tiles} IQ + {metadata_tiles} metadata serial tiles")
