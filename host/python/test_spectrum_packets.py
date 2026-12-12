from dataclasses import replace
import unittest

from spectrum_packets import HEADER_BYTES, Metadata, Reassembly, decode, encode, report_lengths


class SpectrumPacketsTest(unittest.TestCase):
    base = Metadata(2**44, 42, 2, 2240000, 2240010, 3, 7102189, 6313057,
                    16, 0, 3, 0, True, 16, True, False)

    def fixture(self, meta):
        return tuple((-(i % 100), i % 100) if meta.peak else (-(i % 100),)
                     for i in range(meta.bins))

    def test_formats_and_limits(self):
        self.assertEqual(HEADER_BYTES, 64)
        for fft in range(4):
            for bits in (8, 16):
                for peak in (False, True):
                    with self.subTest(fft=fft, bits=bits, peak=peak):
                        meta = replace(self.base, fft=fft, bits=bits, peak=peak)
                        bins = self.fixture(meta)
                        frames = list(encode(0xc0, 2**32 - 1, meta, bins))
                        self.assertEqual([len(frame) for frame in frames],
                                         list(report_lengths(meta.bins, bits, peak)))
                        parts = [decode(0xc0, frame) for frame in frames]
                        self.assertEqual([part.packet for part in parts], [2**32 - 1, *range(len(parts)-1)])
                        decoder = Reassembly()
                        reports = [report for part in parts if (report := decoder.push(part)) is not None]
                        self.assertEqual(reports, [(meta, bins)])

    def test_gap_and_metadata_changes_drop_partial_report(self):
        meta = self.base
        frames = [decode(0xc0, frame) for frame in encode(0xc0, 1, meta, self.fixture(meta))]
        decoder = Reassembly()
        self.assertIsNone(decoder.push(frames[0]))
        self.assertIsNone(decoder.push(frames[2]))
        self.assertEqual(decoder.incomplete, 1)
        decoder.push(frames[0])
        other_radio = replace(meta, channel=1)
        self.assertIsNone(decoder.push(replace(frames[1], metadata=other_radio)))
        self.assertIsNone(decoder.push(replace(frames[1], metadata=replace(meta, epoch=3))))
        self.assertEqual(decoder.incomplete, 2)

    def test_header_and_padding_are_validated(self):
        fixture = next(encode(0xc0, 1, self.base, self.fixture(self.base)))
        with self.assertRaises(ValueError):
            decode(0xc1, fixture)
        broken = bytearray(fixture)
        broken[62] = 99  # Zoom code.
        with self.assertRaises(ValueError):
            decode(0xc0, broken)
        with self.assertRaises(ValueError):
            decode(0xc0, fixture[:-8])

    def test_sequence_fault_and_capture_end_are_counted_per_radio(self):
        meta = self.base
        other = replace(meta, channel=1)
        first = [decode(0xc0, f) for f in encode(0xc0, 7, meta, self.fixture(meta))]
        second = [decode(0xc0, f) for f in encode(0xc0, 2**32 - 1, other, self.fixture(other))]
        decoder = Reassembly()
        decoder.push(first[0])
        decoder.push(second[0])
        self.assertIsNone(decoder.push(replace(first[1], packet=9)))
        self.assertEqual(decoder.incomplete, 1)
        self.assertIsNone(decoder.push(second[1]))
        self.assertEqual(decoder.push(second[2]), (other, self.fixture(other)))
        decoder.push(first[0])
        decoder.finish()
        decoder.finish()
        self.assertEqual(decoder.incomplete, 2)


if __name__ == "__main__":
    unittest.main()
