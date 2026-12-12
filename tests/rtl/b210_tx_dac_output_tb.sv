`timescale 1ns/1ps
module b210_tx_dac_output_tb;
  reg clk = 0, run, rne;
  reg [23:0] sample;
  reg [15:0] idle = 16'h9abc;
  wire [15:0] word_out;
  b210_tx_dac_output dut (.*);

  integer code, index, residue, expected, previous;
  initial begin
    run = 0;
    rne = 0;
    sample = 0;
    #1 clk = 1;
    #1 clk = 0;
    previous = idle;
    for (code = -2048; code < 2048; code = code + 1)
      for (index = 0; index < 9; index = index + 1) begin
        case (index)
          0: residue = 0;
          1: residue = 1;
          2: residue = 2047;
          3: residue = 2048;
          4: residue = 2049;
          5: residue = 4095;
          default: residue = (code * 253 + index * 7963) & 4095;
        endcase
        sample = 24'(code * 4096 + residue);
        rne = index != 7;
        run = index != 8;
        if (!run) expected = idle;
        else if (!rne) expected = int'(sample[23:8]);
        else begin
          expected = code;
          if (residue > 2048 || (residue == 2048 && code % 2 != 0))
            expected = expected + 1;
          if (expected > 2047) expected = 2047;
          expected = (expected & 4095) * 16;
        end
        #1;
        if (word_out !== previous[15:0]) $fatal(1, "Output changed before edge");
        clk = 1;
        #1;
        if (word_out !== expected[15:0])
          $fatal(1, "Sample %h run %b RNE %b expected %h got %h", sample, run, rne, expected[15:0], word_out);
        previous = expected;
        clk = 0;
      end
    $display("TX_DAC_OUTPUT_PASS");
    $finish;
  end
endmodule
