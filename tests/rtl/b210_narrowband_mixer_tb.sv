`timescale 1ns/1ps
module b210_narrowband_mixer_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, in_valid = 0, load_phase = 0;
  reg signed [11:0] sample_i = 0, sample_q = 0;
  reg [63:0] sample_tick = 0;
  reg [31:0] phase_seed = 0, phase_step = 0;
  wire out_valid;
  wire signed [31:0] mixed_i, mixed_q;
  wire [63:0] mixed_tick;

  b210_narrowband_mixer dut (.*);

  integer cycle = -1;
  integer input_fd, fields;
  always @(posedge clk) begin
    if (!reset) cycle = cycle + 1;
    #1;
    if (out_valid) $display("%0d %h %0d %0d", cycle, mixed_tick, mixed_i, mixed_q);
  end

  initial begin
    input_fd = $fopen("mixer_input.txt", "r");
    if (input_fd == 0) $fatal(1, "mixer stimulus unavailable");
    repeat (2) @(negedge clk);
    reset = 0;
    while (!$feof(input_fd)) begin
      fields = $fscanf(input_fd, "%h %d %d %h %d %h %h\n",
                       sample_tick, sample_i, sample_q, phase_step, load_phase, phase_seed, in_valid);
      if (fields != 7) $fatal(1, "bad mixer stimulus");
      @(negedge clk);
    end
    in_valid = 0;
    repeat (3) @(negedge clk);
    $finish;
  end
endmodule
