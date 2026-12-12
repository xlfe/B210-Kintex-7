`timescale 1ns/1ps
module b210_narrowband_packetiser_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, enabled = 1, block_valid = 0;
  reg [31:0] wire_sequence = 32'hffffffff, stream_sequence = 32'hfffffffe;
  reg [31:0] epoch = 32'h12345678, dropped_samples = 32'd256;
  reg [2:0] receiver = 3'd7;
  reg radio = 1;
  reg [7:0] decimation = 112;
  reg [63:0] first_tick = 64'hffffffffffffff50;
  wire block_ready, iq_ready, out_valid, out_last;
  wire [63:0] out_data;
  integer cycles = 0, pair_index = 0;
  wire iq_valid = cycles % 3 != 1;
  wire out_ready = cycles % 5 != 3;
  wire signed [15:0] i0 = pair_index * 2 - 64;
  wire signed [15:0] i1 = i0 + 1;
  wire signed [15:0] q0 = 99 - i0;
  wire signed [15:0] q1 = 99 - i1;
  wire [63:0] iq_pair = {q0, i0, q1, i1};

  b210_narrowband_packetiser dut (.*);

  reg done = 0;
  always @(posedge clk) begin
    cycles <= cycles + 1;
    if (iq_ready && iq_valid)
      pair_index <= pair_index + 1;
    if (out_valid && out_ready) begin
      $display("C2NB %016h %b", out_data, out_last);
      if (out_last) done <= 1;
    end
    if (cycles > 1000) $fatal(1, "timeout");
  end

  initial begin
    repeat (2) @(negedge clk);
    reset = 0;
    block_valid = 1;
    @(negedge clk);
    enabled = 0;
    block_valid = 0;
    decimation = 28;
    first_tick = 1;
    wait (done);
    @(negedge clk);
    if (pair_index != 64 || block_ready) $fatal(1, "invalid packet completion");
    $finish;
  end
endmodule
