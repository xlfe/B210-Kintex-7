`timescale 1ns/1ps
module b210_narrowband_receivers_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, in_valid = 0;
  reg signed [11:0] sample_i = 0, sample_q = 0;
  reg [63:0] sample_tick = 0;
  reg [7:0] configure = 0, enable = 0;
  reg [15:0] rate_select = 0;
  reg [255:0] phase_step = 0, phase_seed = 0, epoch = 0;
  wire [7:0] out_valid;
  wire [511:0] out_tick;
  wire [255:0] out_epoch;
  wire [127:0] out_i, out_q;

  b210_narrowband_receivers dut (.*);

  integer input_fd, fields, channel;
  always @(posedge clk) begin
    #1;
    for (channel = 0; channel < 8; channel = channel + 1)
      if (out_valid[channel])
        $display("CHAN %0d %h %h %0d %0d", channel,
                 out_epoch[32*channel+:32], out_tick[64*channel+:64],
                 $signed(out_i[16*channel+:16]), $signed(out_q[16*channel+:16]));
  end

  initial begin
    input_fd = $fopen("receiver_input.txt", "r");
    if (input_fd == 0) $fatal(1, "receiver stimulus unavailable");
    repeat (2) @(negedge clk);
    reset = 0;
    while (!$feof(input_fd)) begin
      fields = $fscanf(input_fd, "%h %d %d %h %h %h %h %h %h %h\n",
                       sample_tick, sample_i, sample_q, in_valid, configure,
                       enable, rate_select, phase_step, phase_seed, epoch);
      if (fields != 10) $fatal(1, "bad receiver stimulus");
      @(negedge clk);
    end
    in_valid = 0;
    configure = 0;
    repeat (10) @(negedge clk);
    $finish;
  end
endmodule
