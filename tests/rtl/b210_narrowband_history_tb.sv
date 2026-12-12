`timescale 1ns/1ps
module b210_narrowband_history_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, in_valid = 0, load_phase = 0;
  reg signed [11:0] sample_i = 0, sample_q = 0;
  reg [63:0] sample_tick = 0;
  reg [31:0] phase_seed = 0, phase_step = 0;
  reg [1:0] rate_select = 0;
  wire mix_valid, out_valid;
  wire signed [31:0] mixed_i, mixed_q;
  wire [63:0] mixed_tick, out_tick;
  wire signed [15:0] out_i, out_q;

  b210_narrowband_mixer mixer (
    .clk(clk), .reset(reset), .in_valid(in_valid),
    .sample_i(sample_i), .sample_q(sample_q), .sample_tick(sample_tick),
    .load_phase(load_phase), .phase_seed(phase_seed), .phase_step(phase_step),
    .out_valid(mix_valid), .mixed_i(mixed_i), .mixed_q(mixed_q), .mixed_tick(mixed_tick)
  );

  b210_narrowband_history dut (
    .clk(clk), .reset(reset), .restart(1'b0), .in_valid(mix_valid),
    .rate_select(rate_select), .mixed_i(mixed_i), .mixed_q(mixed_q), .mixed_tick(mixed_tick),
    .out_valid(out_valid), .out_tick(out_tick), .out_i(out_i), .out_q(out_q)
  );

  integer input_fd, fields;
  always @(posedge clk) begin
    #1;
    if (out_valid) $display("FIR %h %0d %0d", out_tick, out_i, out_q);
  end

  initial begin
    input_fd = $fopen("history_input.txt", "r");
    if (input_fd == 0) $fatal(1, "history stimulus unavailable");
    repeat (2) @(negedge clk);
    reset = 0;
    while (!$feof(input_fd)) begin
      fields = $fscanf(input_fd, "%h %d %d %h %h %h %h %h\n",
                       sample_tick, sample_i, sample_q, phase_step, load_phase,
                       phase_seed, in_valid, rate_select);
      if (fields != 8) $fatal(1, "bad history stimulus");
      @(negedge clk);
    end
    in_valid = 0;
    repeat (10) @(negedge clk);
    $finish;
  end
endmodule
