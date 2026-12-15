import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from dataclasses import replace

from codec import Lane, decode, encode
from window_budget import WINDOW_TICKS, lane_samples

SID = 0xC0


class MixedRateTest(unittest.TestCase):
    def test_split_and_sequence_wrap(self):
        tick = 1 << 35
        lanes = [Lane(i, 10 + i, 2, tick + i, i, bytes([i]) * 640) for i in range(16)]
        frames = encode(SID, 0xFFFFFFFF, tick, 0xFFFF, reversed(lanes))
        self.assertEqual([len(frame) for frame in frames], [8016, 2704])
        parts = [decode(SID, frame) for frame in frames]
        self.assertEqual([(part.sequence, part.index, part.count) for part in parts],
                         [(0xFFFFFFFF, 0, 2), (0, 1, 2)])
        self.assertEqual([lane for part in parts for lane in part.lanes], lanes)

    def test_lane_reconfiguration_isolated_in_reference(self):
        start = WINDOW_TICKS
        old = (Lane(0, 0, 1, start, 0, bytes(4 * lane_samples(start, 224))),
               Lane(1, 0, 5, start + 13, 7, bytes(4 * lane_samples(start, 123, start + 13))))
        original = encode(SID, 0, start, 3, old)[0]
        new_start = start + WINDOW_TICKS
        # Change lane 0 to 50 kS/s at the boundary. Lane 1 keeps its old grid.
        steady_first = old[1].tick + len(old[1].iq) // 4 * 123
        steady = replace(old[1], tick=steady_first, sequence=1,
                         iq=bytes(4 * lane_samples(new_start, 123, old[1].tick)))
        changed = replace(old[0], tick=new_start, epoch=2,
                          iq=bytes(4 * lane_samples(new_start, 1120, new_start)))
        retuned = decode(SID, encode(SID, 1, new_start, 3, [changed, steady])[0])
        sparse = decode(SID, encode(SID, 1, new_start, 3, [steady])[0])
        self.assertEqual(decode(SID, original).lanes, old)
        self.assertEqual((retuned.lanes[1], sparse.lanes[0]), (steady, steady))
        self.assertEqual((retuned.present, sparse.present, sparse.cohort), (3, 2, 3))

    @unittest.skipUnless(os.environ.get("CAPABILITY_DECODER"), "No native decoder supplied")
    def test_native_agrees_with_reference(self):
        native = os.environ["CAPABILITY_DECODER"]
        tick = (1 << 39) + 100
        frame = encode(SID, 0xFFFFFFFF, tick, 9, [
            Lane(0, 1, 2, tick + 3, 12, bytes.fromhex("00 80 34 12")),
            Lane(3, 9, 8, tick, 0, bytes.fromhex("2a 00 d6 ff ff ff 00 00"), 1),
        ])[0]
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "frame.bin"
            path.write_bytes(frame)
            actual = json.loads(subprocess.check_output([native, path]))
            part = decode(SID, frame)
            self.assertEqual(actual["sequence"], part.sequence)
            self.assertEqual(actual["window_tick"], part.tick)
            self.assertEqual(actual["cohort"], part.cohort)
            self.assertEqual(actual["present"], part.present)
            self.assertEqual((actual["part"], actual["parts"]), (part.index, part.count))
            expected_iq = ([4660, -32768], [-42, 42, 0, -1])
            for lane, values, iq in zip(part.lanes, actual["lanes"], expected_iq, strict=True):
                self.assertEqual(values, {
                    "lane": lane.lane, "sequence": lane.sequence, "epoch": lane.epoch,
                    "tick": lane.tick, "dropped": lane.dropped, "flags": lane.flags,
                    "iq": iq,
                })
            path.write_bytes(frame[:-8])
            self.assertEqual(subprocess.run([native, path], capture_output=True).returncode, 1)

    def test_padding_and_truncation(self):
        frame = encode(SID, 10, 0, 1, [Lane(0, 1, 2, 3, 4, b"IQ00")])[0]
        for offset in (0, 4, 8, 16, 20, 36, 40, 46, 47, 70, len(frame) - 1):
            damaged = bytearray(frame)
            damaged[offset] ^= 0x80
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode(SID, damaged)
        with self.assertRaises(ValueError):
            decode(SID, frame[:-8])

if __name__ == "__main__":
    unittest.main()
