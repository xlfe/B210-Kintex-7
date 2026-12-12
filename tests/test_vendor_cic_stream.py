from pathlib import Path
from random import Random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dsp_reference import vendor_cic_stream


def test_vendor_cic_streams_all_rates(tmp_path):
    dsp = next((ROOT / "fpga").glob("*.srcs/**/dsp/cic_interp.v")).parent
    rng = Random(210)
    vectors = tmp_path / "vectors.txt"
    with vectors.open("w") as stream:
        for rate in range(1, 129):
            # The output register is not reset directly. Two disabled
            # edges clear the datapath and then expose the cleared result.
            stream.write(f"{rate} 0 0 0 0\n" * 2)
            samples = [((1 << 17) - 1) if i < 5 * rate else rng.randrange(-(1 << 17), 1 << 17)
                       for i in range(14 * rate)]
            rx = vendor_cic_stream(samples, rate, "rx", 24)
            tx = vendor_cic_stream(samples, rate, "tx", 18)
            for sample, expected_rx, expected_tx in zip(samples, rx, tx, strict=True):
                stream.write(
                    f"{rate} 1 {sample & ((1 << 18) - 1):x} "
                    f"{expected_rx & ((1 << 24) - 1):x} {expected_tx & ((1 << 18) - 1):x}\n"
                )
    bench = tmp_path / "bench.v"
    bench.write_text("""module bench;
  reg clock = 0, enable = 0;
  reg [7:0] rate;
  reg [17:0] sample;
  wire [23:0] rx;
  wire [17:0] tx;
  wire slow;
  reg [23:0] expected_rx;
  reg [17:0] expected_tx;
  integer file, fields, cycle = 0, total = 0;
  cic_strober strober(clock, 1'b0, enable, rate, 1'b1, slow);
  cic_decim #(.bw(24)) decimator(clock, 1'b0, enable, rate, 1'b1, slow,
      {{6{sample[17]}}, sample}, rx);
  cic_interp #(.bw(18)) interpolator(clock, 1'b0, enable, rate, slow, 1'b1, sample, tx);
  initial begin
    file = $fopen("vectors.txt", "r");
    while (!$feof(file)) begin
      fields = $fscanf(file, "%d %d %h %h %h\\n", rate, enable, sample, expected_rx, expected_tx);
      if (fields != 5) $fatal(1, "Invalid vector at row %0d", total);
      #1;
      if (enable && slow !== ((cycle + 1) % rate == 0))
        $fatal(1, "Strobe mismatch at rate %0d cycle %0d", rate, cycle);
      clock = 1;
      #1;
      if (enable && (rx !== expected_rx || tx !== expected_tx))
        $fatal(1, "rate=%0d cycle=%0d RX=%h expected=%h TX=%h expected=%h",
            rate, cycle, rx, expected_rx, tx, expected_tx);
      cycle = enable ? cycle + 1 : 0;
      total = total + 1;
      clock = 0;
    end
    if (total != 115840) $fatal(1, "Unexpected vector count: %0d", total);
    $finish;
  end
endmodule
""")
    rtl = ("cic_strober", "cic_decim", "cic_interp", "cic_dec_shifter",
           "cic_int_shifter", "sign_extend")
    subprocess.run(
        ["iverilog", "-g2012", "-s", "bench", "-o", "sim", str(bench),
         *(str(dsp / f"{module}.v") for module in rtl)],
        cwd=tmp_path, check=True,
    )
    subprocess.run(["vvp", "sim"], cwd=tmp_path, check=True)
