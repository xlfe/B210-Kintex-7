`timescale 1ns/1ps
module b210_narrowband_fir_mac_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, in_valid = 0, first = 0, last = 0;
  reg [63:0] aperture_tick = 0;
  reg [255:0] first_i, first_q, second_i, second_q;
  reg [183:0] coefficients;
  reg signed [31:0] centre_i, centre_q;
  reg signed [22:0] centre_coefficient;
  wire out_valid;
  wire [63:0] out_tick;
  wire signed [15:0] out_i, out_q;

  b210_narrowband_fir_mac dut (.*);

  integer input_fd, fields;
  always @(posedge clk) begin
    #1;
    if (out_valid) $display("FIR %h %0d %0d", out_tick, out_i, out_q);
  end

  initial begin
    input_fd = $fopen("fir_input.txt", "r");
    if (input_fd == 0) $fatal(1, "FIR stimulus unavailable");
    repeat (2) @(negedge clk);
    reset = 0;
    while (!$feof(input_fd)) begin
      fields = $fscanf(input_fd, "%h %h %h %h %h %h %h %h %h %h %h %h\n",
                       aperture_tick, in_valid, first, last, first_i, first_q, second_i, second_q,
                       coefficients, centre_i, centre_q, centre_coefficient);
      if (fields != 12) $fatal(1, "bad FIR stimulus");
      @(negedge clk);
    end
    in_valid = 0;
    repeat (6) @(negedge clk);
    $finish;
  end
endmodule
