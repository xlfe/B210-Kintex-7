# Host tools for capability mode

Low-level tools for the capability image. They are the libraries and
clients used to qualify the release. A full operator application is
not part of this release.

Capability features need the patched UHD in this release. It exposes
the C0 stream and its counters under `/mboards/0/kintex_c0`. Stock UHD
runs the standard receive chains with every image.

## Python (`python/`)

| Module | Purpose |
| --- | --- |
| `window_budget.py` | Window timing and frame-size limits for the lane stream |
| `codec.py` | Encode and decode one mixed-rate lane frame |
| `reassembly.py` | Rebuild windows from frame parts and detect loss, stops and retunes |
| `spectrum_packets.py` | Encode and decode spectrum reports |
| `lane_user_control.py` | Queue, apply and read back lane settings. Refuses rates outside each slot's ceiling |
| `spectrum_user_control.py` | Apply spectrum profiles. Warns on settings outside the released profile |

The control modules work through any object with `peek64(address)`
and `poke32(address, value)` methods for the radio's user registers.

Run the tests:

```sh
cd host/python
python3 -m pytest
```

## C++ (`cpp/`)

| Program | Purpose |
| --- | --- |
| `b210-capability-decode` | Decode one lane frame from a file to JSON. No UHD needed |
| `b210-read-dna` | Read the FPGA's factory-unique DNA |
| `b210-capability-rx` | Reference receiver from the release qualification: spectrum, lanes, retune checks and a continuity audit |

Build with CMake, against the patched UHD:

```sh
cmake -S host/cpp -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build
```

`b210-capability-rx` takes:

```text
b210-capability-rx DEVICE_ARGS EXPECTED_BOARD_DNA SECONDS_PER_STAGE OUTPUT [BUILD_ID [PAUSE_US]]
```

Read the board's DNA with `b210-read-dna` first. Use build ID
`ca08000000000006` for the released capability image.

The decoder emits each JSON `iq` pair in I, Q order. In a C2MX v1
payload word, I occupies bits 31:16 and Q occupies bits 15:0.

With `test_codec.py`, set `CAPABILITY_DECODER` to the built
`b210-capability-decode` to cross-check the native decoder against the
Python one.
