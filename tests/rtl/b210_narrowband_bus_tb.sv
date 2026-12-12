`timescale 1ns/1ps
module b210_narrowband_bus_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, enabled = 0;
  reg [7:0] pending = 0, offer = 0;
  reg [31:0] next_epoch = 1;
  wire [7:0] block_ready, iq_ready, iq_valid;
  wire [255:0] block_sequence, block_epoch, block_dropped;
  wire [511:0] block_tick, iq_pair;
  wire [63:0] block_decimation;
  wire busy, ext_valid, ext_ready, ext_last, out_valid, out_last;
  wire [63:0] ext_data, out_data;
  integer cycles = 0, packets = 0, starts = 0;
  wire out_ready = cycles % 7 != 2;
  reg stock = 0;
  wire stock_ready;
  reg at_start = 1;

  b210_narrowband_bus dut (
    .clk(clk), .reset(reset), .enabled(enabled), .block_valid(pending), .block_barrier(8'd0), .block_ready(block_ready),
    .block_sequence(block_sequence), .block_epoch(block_epoch), .block_dropped(block_dropped),
    .block_tick(block_tick), .block_decimation(block_decimation),
    .iq_valid(iq_valid), .iq_ready(iq_ready), .iq_pair(iq_pair), .busy(busy),
    .out_valid(ext_valid), .out_ready(ext_ready), .out_last(ext_last), .out_data(ext_data)
  );
  b210_rx_extension_mux mux (
    .clk(clk), .reset(reset), .stock_data(64'h00000008000000a0),
    .stock_last(1'b1), .stock_valid(stock), .stock_ready(stock_ready),
    .extension_data(ext_data), .extension_last(ext_last), .extension_valid(ext_valid),
    .extension_ready(ext_ready), .out_data(out_data), .out_last(out_last),
    .out_valid(out_valid), .out_ready(out_ready)
  );

  genvar n;
  generate
    for (n = 0; n < 8; n = n + 1) begin : source
      reg [6:0] remaining = 0;
      reg [31:0] sample_epoch = 0;
      wire signed [15:0] i0 = 100*n + sample_epoch*1000 + (64-remaining)*2;
      wire signed [15:0] i1 = i0 + 1;
      wire signed [15:0] q0 = -i0;
      wire signed [15:0] q1 = -i1;
      assign iq_pair[64*n+:64] = {q0, i0, q1, i1};
      assign iq_valid[n] = remaining != 0 && (cycles % 5) != n % 5;
      assign block_sequence[32*n+:32] = next_epoch - 1;
      assign block_epoch[32*n+:32] = next_epoch;
      assign block_dropped[32*n+:32] = 0;
      assign block_tick[64*n+:64] = next_epoch*100000 + n*10000;
      assign block_decimation[8*n+:8] = 28;
      always @(posedge clk) begin
        if (offer[n])
          pending[n] <= 1;
        if (block_ready[n] && pending[n]) begin
          if (remaining != 0) $fatal(1, "selected an overlapping block");
          pending[n] <= 0;
          remaining <= 64;
          sample_epoch <= next_epoch;
        end
        if (iq_valid[n] && iq_ready[n])
          remaining <= remaining - 1;
      end
    end
  endgenerate

  always @(posedge clk) begin
    cycles <= cycles + 1;
    if (stock && stock_ready)
      stock <= 0;
    if (ext_valid && ext_ready) begin
      if (at_start) starts <= starts + 1;
      at_start <= ext_last;
      if (ext_last) packets <= packets + 1;
    end
    if (out_valid && out_ready)
      $display("WIRE %016h %b", out_data, out_last);
    if (cycles > 3000) $fatal(1, "timeout");
  end

  initial begin
    repeat (2) @(negedge clk);
    reset = 0;
    enabled = 1;
    offer = 8'hff;
    @(negedge clk);
    offer = 0;
    wait (starts == 1);
    @(negedge clk);
    stock = 1;
    wait (starts == 2);
    @(negedge clk);
    enabled = 0;
    wait (!busy);
    @(negedge clk);
    if (packets != 2 || pending != 0) $fatal(1, "lease drain failed");
    next_epoch = 3;
    enabled = 1;
    offer = 8'h84;
    @(negedge clk);
    offer = 0;
    wait (packets == 4);
    @(negedge clk);
    if (busy) $fatal(1, "arbitration did not drain");
    $display("C2NB_BUS_PASS");
    $finish;
  end
endmodule
