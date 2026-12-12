`timescale 1ns/1ps
module b210_narrowband_lease_tb;
  reg radio_clk = 0, bus_clk = 0;
  always #8 radio_clk = !radio_clk;
  always #5 bus_clk = !bus_clk;
  reg bus_reset = 1, lease = 0, in_valid = 0;
  reg [31:0] in_iq = 0, in_epoch = 0;
  reg [63:0] in_tick = 0;
  wire radio_reset, radio_enabled, bus_enabled, closing, busy;
  wire [7:0] barriers_drained, seal_ready, seal, block_barrier;
  wire [7:0] block_valid, block_ready, iq_valid, iq_ready;
  wire [255:0] block_sequence, block_epoch, block_dropped;
  wire [511:0] block_tick, iq_pair;
  wire [63:0] block_decimation;
  wire out_valid, out_last;
  wire [63:0] out_data;
  integer packets = 0, cycles = 0, barriers = 0;
  reg permit_packet = 0;

  b210_narrowband_lease session (.*);
  b210_narrowband_bus bus (
    .clk(bus_clk), .reset(bus_reset), .enabled(bus_enabled), .block_valid(block_valid),
    .block_barrier(block_barrier), .barriers_drained(barriers_drained), .block_ready(block_ready),
    .block_sequence(block_sequence), .block_epoch(block_epoch), .block_dropped(block_dropped),
    .block_tick(block_tick), .block_decimation(block_decimation),
    .iq_valid(iq_valid), .iq_ready(iq_ready), .iq_pair(iq_pair), .busy(busy),
    .out_valid(out_valid), .out_ready(cycles % 5 != 3), .out_last(out_last), .out_data(out_data)
  );

  genvar channel;
  generate
    for (channel = 0; channel < 8; channel = channel + 1) begin : queues
      b210_narrowband_block_fifo fifo (
        .radio_clk(radio_clk), .radio_reset(radio_reset), .enabled(radio_enabled),
        .seal(seal[channel]), .seal_ready(seal_ready[channel]), .in_valid(in_valid && channel == 0),
        .in_iq(in_iq), .in_tick(in_tick), .in_epoch(in_epoch), .in_decimation(8'd28),
        .bus_clk(bus_clk), .bus_reset(bus_reset), .block_valid(block_valid[channel]),
        .block_barrier(block_barrier[channel]), .block_ready(block_ready[channel]),
        .block_sequence(block_sequence[channel*32+:32]), .block_epoch(block_epoch[channel*32+:32]),
        .block_dropped(block_dropped[channel*32+:32]), .block_tick(block_tick[channel*64+:64]),
        .block_decimation(block_decimation[channel*8+:8]), .iq_valid(iq_valid[channel]),
        .iq_ready(iq_ready[channel]), .iq_pair(iq_pair[channel*64+:64])
      );
    end
  endgenerate

  task send(input [31:0] tag, input [63:0] tick);
    integer n;
    reg signed [15:0] i, q;
    begin
      @(negedge radio_clk);
      in_epoch = tag;
      for (n = 0; n < 128; n = n + 1) begin
        i = n + 100 * tag;
        q = -i;
        in_iq = {q, i};
        in_tick = tick + n * 28;
        in_valid = 1;
        @(negedge radio_clk);
      end
      in_valid = 0;
    end
  endtask

  always @(posedge bus_clk) begin
    cycles <= cycles + 1;
    if (|barriers_drained)
      barriers <= barriers + 1;
    if (out_valid && cycles % 5 != 3) begin
      if (!permit_packet) $fatal(1, "block escaped from a closed lease");
      $display("C2NB %016h %b", out_data, out_last);
      if (out_last) packets <= packets + 1;
    end
    if (cycles > 6000) $fatal(1, "timeout");
  end

  initial begin
    repeat (30) @(negedge bus_clk);
    bus_reset = 0;
    repeat (30) @(negedge bus_clk);
    // A one-cycle initial lease must still close across the slower radio clock.
    lease = 1;
    @(negedge bus_clk);
    lease = 0;
    @(negedge bus_clk);
    lease = 1;
    wait (bus_enabled);
    if (barriers != 8) $fatal(1, "short lease did not drain all markers");

    // Close while the radio FIFO is still copying data for the old epoch.
    send(1, 1000);
    @(negedge bus_clk);
    lease = 0;
    @(negedge bus_clk);
    lease = 1;
    wait (bus_enabled);
    if (barriers != 16 || busy) $fatal(1, "rapid reopen raced the old queue");

    permit_packet = 1;
    send(2, 20000);
    wait (packets == 1);
    repeat (30) @(negedge bus_clk);
    if (busy || closing) $fatal(1, "new session did not drain");
    $display("C2NB_LEASE_PASS barriers=16");
    $finish;
  end
endmodule
