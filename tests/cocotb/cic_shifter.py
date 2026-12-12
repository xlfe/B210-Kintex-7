"""Exercise the vendor CIC shifter through the portable simulator interface."""
from random import Random

import cocotb
from cocotb.triggers import Timer

from dsp_reference import round_nearest_even_saturate, signed_wrap


@cocotb.test()
async def width_reduction(dut):
    rng = Random(210)
    bits = len(dut.signal_out)
    input_limit = 1 << (len(dut.signal_in) - 1)
    output_limit = 1 << (bits - 1)
    order = 4 if dut._name == "cic_dec_shifter" else 3
    for rate in range(1, 129):
        dut.rate.value = rate
        values = (0, -1, -input_limit, input_limit - 1)
        shift = (rate**order - 1).bit_length()
        scale = 1 << shift
        half = scale // 2
        boundaries = tuple(
            sample for level in (-output_limit - 1, -output_limit, -3, -2, 2, 3, output_limit - 1, output_limit)
            for delta in (-1, 0, 1)
            if -input_limit <= (sample := level * scale + half + delta) < input_limit
        )
        random_values = tuple(rng.randrange(-input_limit, input_limit) for _ in range(16))
        for value in (*values, *boundaries, *random_values):
            dut.signal_in.value = value & ((2 * input_limit) - 1)
            for mode in (0, 1):
                dut.round_enable.value = mode
                await Timer(1, unit="ns")
                expected = (round_nearest_even_saturate(value, shift, bits) if mode
                            else signed_wrap(value >> shift, bits))
                assert int(dut.signal_out.value) == expected & ((2 * output_limit) - 1), (rate, value, mode)
