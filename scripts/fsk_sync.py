"""Recognise exact DMR, P25 Phase 1 and NXDN sync patterns in recovered dibits."""

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from b210_fsk import decode


# Dibits in order from lowest to highest frequency deviation.
DIBITS = np.array([3, 2, 0, 1])
PROFILES = {
    "dmr": {
        "symbol_rate": 4800,
        "tones": [-1944, -648, 648, 1944],
        "sync": {
            "base-voice": "755FD7DF75F7",
            "base-data": "DFF57D75DF5D",
            "mobile-voice": "7F7D5DD57DFD",
            "mobile-data": "D5D7F77FD757",
        },
    },
    "p25-phase-1-c4fm": {
        "symbol_rate": 4800,
        "tones": [-1800, -600, 600, 1800],
        "sync": {"frame": "5575F5FF77FF"},
    },
    "nxdn-4800": {
        "symbol_rate": 2400,
        "tones": [-1050, -350, 350, 1050],
        "sync": {"frame": "CDF59"},
        "repeat_symbols": 192,
    },
    "nxdn-9600": {
        "symbol_rate": 4800,
        "tones": [-2100, -700, 700, 2100],
        "sync": {"frame": "CDF59"},
        "repeat_symbols": 192,
    },
}


def sync_dibits(word):
    value = int(word, 16)
    return np.array([(value >> shift) & 3 for shift in range(4 * len(word) - 2, -1, -2)])


def scan(iq, metadata, channel, block_size, carrier_offset, max_carrier_offset=None):
    evidence = []
    for mode, profile in PROFILES.items():
        patterns = [(label, word, sync_dibits(word)) for label, word in profile["sync"].items()]
        spans = decode(iq, metadata, channel, profile["symbol_rate"], profile["tones"], block_size,
                       carrier_offset=carrier_offset, max_carrier_offset=max_carrier_offset)
        for span in spans:
            observed = DIBITS[span["symbol_indices"]]
            for label, word, expected in patterns:
                if len(observed) < len(expected):
                    continue
                windows = sliding_window_view(observed, len(expected))
                matches = np.flatnonzero(np.all(windows == expected, axis=1))
                repeat = profile.get("repeat_symbols")
                if repeat is not None:
                    matches = matches[np.isin(matches + repeat, matches)]
                for match in matches:
                    evidence.append({
                        "mode": mode, "sync_type": label, "sync_hex": word,
                        "symbol_rate": profile["symbol_rate"],
                        "carrier_offset_hz": span["carrier_offset_hz"],
                        "confirmation_spacing_symbols": repeat,
                        "first_input_sample_index": (
                            span["first_input_sample_index"] + int(match) * span["samples_per_symbol"]
                        ),
                    })
    return sorted(evidence, key=lambda item: item["first_input_sample_index"])
