from dataclasses import replace
import unittest

from codec import Lane, decode, encode
from reassembly import Reassembly
from window_budget import WINDOW_TICKS

SID = 0xC0


def parts(tick, sequence, cohort, lanes):
    return [decode(SID, frame) for frame in encode(SID, sequence, tick, cohort, lanes)]


class ReassemblyTest(unittest.TestCase):
    def test_split_loss_and_sequence_wrap(self):
        receiver = Reassembly()
        one, two = parts(0, 0xfffffffe, 0xffff,
                         [Lane(i, 0, 1, i, 0, bytes(640)) for i in range(16)])
        self.assertEqual(receiver.push(one), [])
        next_window = parts(WINDOW_TICKS, 0, 1, [Lane(0, 160, 1, WINDOW_TICKS, 0, bytes(4))])[0]
        partial, next_result = receiver.push(next_window)
        self.assertEqual((partial.missing_parts, next_result.missing_parts), ((1,), ()))
        self.assertEqual(receiver.transport_gaps, 1)
        self.assertEqual(next_result.lane_events, ())

    def test_sparse_lane_and_reconfiguration(self):
        receiver = Reassembly()
        a, b = Lane(0, 4, 1, 0, 0, bytes(4)), Lane(1, 2, 2, 0, 7, bytes(8))
        receiver.push(parts(0, 10, 3, [a, b])[0])
        changed = replace(a, tick=WINDOW_TICKS, epoch=2, sequence=0)
        out = receiver.push(parts(WINDOW_TICKS, 11, 3, [changed])[0])[0]
        self.assertEqual(out.lane_events, ((0, "epoch_change"),))
        self.assertEqual(out.missing_parts, ())
        returned = replace(b, tick=2 * WINDOW_TICKS, sequence=5, dropped=9)
        out = receiver.push(parts(2 * WINDOW_TICKS, 12, 3, [returned])[0])[0]
        self.assertEqual(out.lane_events, ((1, "lane_sequence_gap"), (1, "fpga_drop_counter_advance")))

    def test_sample_sequence_wrap_and_nonzero_origin(self):
        receiver = Reassembly()
        first = Lane(0, 0xfffffffe, 4, 172, 0, bytes(12))
        second = replace(first, sequence=1, tick=172 + WINDOW_TICKS)
        receiver.push(parts(100, 20, 1, [first])[0])
        out = receiver.push(parts(100 + WINDOW_TICKS, 21, 1, [second])[0])[0]
        self.assertEqual(out.lane_events, ())

    def test_duplicate_leaves_pending_window_intact(self):
        receiver = Reassembly()
        one, two = parts(0, 1, 0xffff, [Lane(i, 0, 0, 0, 0, bytes(640)) for i in range(16)])
        receiver.push(one)
        with self.assertRaises(ValueError):
            receiver.push(one)
        out = receiver.push(two)[0]
        self.assertEqual(len(out.lanes), 16)
        self.assertEqual(out.missing_parts, ())
        self.assertEqual(receiver.transport_gaps, 0)


if __name__ == "__main__":
    unittest.main()
