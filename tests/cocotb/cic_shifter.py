"""Exercise the vendor CIC shifter through the portable simulator interface."""
from random import Random

import cocotb
from cocotb.triggers import Timer

from dsp_reference import vendor_cic_width_reduce


@cocotb.test()
async def width_reduction(dut):
    rng = Random(210)
    for rate in range(1, 129):
        dut.rate.value = rate
        values = (0, -1, -(1 << 51), (1 << 51) - 1)
        for value in (*values, *(rng.randrange(-(1 << 51), 1 << 51) for _ in range(16))):
            dut.signal_in.value = value & ((1 << 52) - 1)
            await Timer(1, unit="ns")
            expected = vendor_cic_width_reduce(value, rate) & ((1 << 24) - 1)
            assert int(dut.signal_out.value) == expected, (rate, value)
