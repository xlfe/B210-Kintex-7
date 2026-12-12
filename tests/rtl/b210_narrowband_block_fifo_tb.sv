`timescale 1ns/1ps
module b210_narrowband_block_fifo_tb;
  reg radio_clk = 0, bus_clk = 0;
  always #8 radio_clk = !radio_clk;
  always #5 bus_clk = !bus_clk;
  reg radio_reset = 1, bus_reset = 1, enabled = 1, in_valid = 0;
  reg [31:0] in_iq = 0, in_epoch = 0;
  reg [63:0] in_tick = 0;
  reg [7:0] in_decimation = 28;
  wire [31:0] dropped_samples;
  wire seal = 1'b0;
  wire seal_ready, block_barrier;
  wire block_valid, block_ready, iq_valid, iq_ready;
  wire [31:0] block_sequence, block_epoch, block_dropped;
  wire [63:0] block_tick, iq_pair;
  wire [7:0] block_decimation;

  b210_narrowband_block_fifo fifo (.*);

  reg [31:0] wire_sequence = 0;
  wire out_valid, out_last;
  wire [63:0] out_data;
  reg accepting = 0;
  integer cycles = 0, packets = 0;
  wire out_ready = accepting && cycles % 5 != 3;
  b210_narrowband_packetiser packetiser (
    .clk(bus_clk), .reset(bus_reset), .enabled(accepting),
    .block_valid(block_valid), .block_ready(block_ready), .wire_sequence(wire_sequence),
    .stream_sequence(block_sequence), .epoch(block_epoch), .receiver(3'd4),
    .radio(1'b0), .decimation(block_decimation), .dropped_samples(block_dropped),
    .first_tick(block_tick), .iq_valid(iq_valid), .iq_ready(iq_ready), .iq_pair(iq_pair),
    .out_valid(out_valid), .out_ready(out_ready), .out_last(out_last), .out_data(out_data)
  );

  task send(input integer count, input integer first, input [63:0] tick,
            input [31:0] tag, input [7:0] rate);
    integer n;
    reg signed [15:0] i, q;
    begin
      @(negedge radio_clk);
      in_epoch = tag;
      in_decimation = rate;
      for (n = 0; n < count; n = n + 1) begin
        i = first + n;
        q = -i;
        in_iq = {q, i};
        in_tick = tick + n * rate;
        in_valid = 1;
        @(negedge radio_clk);
      end
      in_valid = 0;
    end
  endtask

  always @(posedge bus_clk) begin
    cycles <= cycles + 1;
    if (out_valid && out_ready) begin
      $display("C2NB %016h %b", out_data, out_last);
      if (out_last) begin
        packets <= packets + 1;
        wire_sequence <= wire_sequence + 1;
      end
    end
    if (cycles > 6000) $fatal(1, "timeout");
  end

  initial begin
    repeat (30) @(negedge radio_clk);
    radio_reset = 0;
    @(negedge bus_clk);
    bus_reset = 0;
    repeat (30) @(negedge radio_clk);
    send(128, 0, 10000, 1, 28);
    repeat (90) @(negedge radio_clk);
    send(128, 128, 10000 + 128 * 28, 1, 28);
    if (dropped_samples != 128) $fatal(1, "expected a complete block drop");
    @(negedge bus_clk);
    accepting = 1;
    wait (packets == 1);
    repeat (30) @(negedge radio_clk);
    send(5, 1000, 100000, 2, 56);
    send(128, 2000, 200000, 3, 112);
    wait (packets == 2);
    repeat (20) @(negedge bus_clk);
    if (dropped_samples != 133 || block_valid || iq_valid) $fatal(1, "drop or alignment mismatch");
    $display("C2NB_BLOCK_FIFO_PASS dropped=133");
    $finish;
  end
endmodule
