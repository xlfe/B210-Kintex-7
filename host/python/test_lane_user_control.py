import unittest

import lane_user_control as control


class Registers:
    def __init__(self, lanes=2, build=0):
        self.selected = 0
        self.state = [(7, 0, 0), (0xffffffff, 0, 0)] + [(1, 0, 0)] * (lanes - 2)
        self.build = build
        self.pending = 0
        self.rejected = False
        self.writes = []

    def poke32(self, address, word):
        self.writes.append((address, word))
        if address == control.SELECT:
            self.selected = word
        if address == control.COMMAND:
            if word == 0x80000000:
                self.rejected = False
            else:
                self.pending |= 1 << word

    def peek64(self, address):
        epoch, format_word, phase_word = self.state[self.selected]
        if address == control.BANK_STATUS:
            return (control.SIGNATURE << 40) | (len(self.state) << 33) | (self.rejected << 32) | self.pending
        if address == control.BUILD_ID:
            return self.build
        if address == control.LANE_STATUS:
            return (self.selected << 39) | (format_word << 32) | epoch
        if address == control.LANE_PHASE:
            return (self.selected << 32) | phase_word
        raise AssertionError(f"Unexpected read address {address}")


class LaneUserControlTest(unittest.TestCase):
    def test_submit_and_confirm_epoch_wrap(self):
        regs = Registers()
        expected = control.submit(regs, 1, 250_000, 7_000_000, profile=1)
        self.assertEqual(expected, control.LaneState(1, 0, 0xe0000000, 3, 1))
        self.assertEqual(regs.writes, [
            (control.SELECT, 1), (control.COMMAND, 0x80000000), (control.PHASE, 0xe0000000),
            (control.PROFILE, 11), (control.COMMAND, 1),
        ])
        self.assertFalse(control.applied(regs, expected))
        regs.pending = 0
        regs.state[1] = (0, 11, 0xe0000000)
        self.assertTrue(control.applied(regs, expected))
        self.assertEqual(control.read_lane(regs, 0).epoch, 7)

    def test_pending_and_bad_values_do_not_queue_updates(self):
        regs = Registers()
        regs.pending = 1
        with self.assertRaisesRegex(RuntimeError, "pending"):
            control.submit(regs, 0, 25_000, 0)
        for lane, rate, offset in ((2, 2_000_000, 0), (0, 1000, 0), (0, 25_000, 28_000_000)):
            with self.assertRaises(ValueError):
                control.submit(regs, lane, rate, offset)
        self.assertNotIn(control.COMMAND, [address for address, _ in regs.writes])

    def test_rejected_or_mismatched_update_is_visible(self):
        regs = Registers()
        expected = control.LaneState(1, 0, 0, 0, 0)
        with self.assertRaisesRegex(RuntimeError, "differs"):
            control.applied(regs, expected)
        regs.rejected = True
        with self.assertRaisesRegex(RuntimeError, "rejected"):
            control.applied(regs, expected)

    def test_mixed_n8_rejects_out_of_slot_rates_before_any_write(self):
        high = {2_000_000, 1_000_000, 500_000, 250_000, 200_000, 100_000, 50_000}
        medium = {250_000, 200_000, 100_000, 50_000}
        low = {50_000}
        for lane, allowed in enumerate([high, medium, low, low] * 2):
            for rate in (*control.RATE_INDICES, 51_000):
                with self.subTest(lane=lane, rate=rate):
                    regs = Registers(lanes=8, build=0xCA08000000000006)
                    if rate in allowed:
                        expected = control.submit(regs, lane, rate, 0)
                        self.assertEqual(expected.rate_index, control.RATE_INDICES[rate])
                    else:
                        with self.assertRaisesRegex(ValueError, f"lane {lane}.*Choose"):
                            control.submit(regs, lane, rate, 0)
                        self.assertEqual(regs.writes, [])


if __name__ == "__main__":
    unittest.main()
