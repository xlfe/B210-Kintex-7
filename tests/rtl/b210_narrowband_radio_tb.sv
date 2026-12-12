`timescale 1ns/1ps
module b210_narrowband_radio_tb;
  reg radio_clk = 0, bus_clk = 0;
  always #8 radio_clk = !radio_clk;
  always #5 bus_clk = !bus_clk;
  reg bus_rst = 1, radio_rst = 1, lease = 0;
  wire [23:0] adc = {12'sd511, -12'sd384};
  reg [63:0] tick = 1000;
  reg [40:0] settings_write = 0;
  reg [7:0] settings_slot = 0;
  wire [63:0] settings_readback, out_data;
  wire busy, out_valid, out_last;
`ifdef C2C_ALL_RECEIVERS
  localparam CHANNELS = 8, BLOCKS = 3;
`else
  localparam CHANNELS = 1, BLOCKS = 1;
`endif
  integer cycles = 0, packets = 0, channel;
  wire out_ready = cycles % 6 != 0;
  reg first_sample = 0;

  b210_narrowband_radio dut (.*);

  always @(posedge radio_clk) begin
    tick <= tick + 1;
    if (dut.radio_enabled && !first_sample) begin
      $display("C2NB_RADIO_SAMPLE %016h", tick);
      first_sample <= 1;
    end
  end

  task write_setting(input [7:0] address, input [31:0] data);
    begin
      @(negedge radio_clk);
      settings_write = {1'b1, address, data};
      @(negedge radio_clk);
      settings_write = 0;
    end
  endtask

  always @(posedge bus_clk) begin
    cycles <= cycles + 1;
    if (out_valid && out_ready) begin
      $display("C2NB %016h %b", out_data, out_last);
      if (out_last) packets <= packets + 1;
    end
    if (cycles > 30000) $fatal(1, "timeout");
  end

  initial begin
    repeat (30) @(negedge bus_clk);
    bus_rst = 0;
    repeat (30) @(negedge radio_clk);
    radio_rst = 0;
    for (channel = 0; channel < CHANNELS; channel = channel + 1) begin
      write_setting(8'd64 + 4 * channel, 0);
      write_setting(8'd65 + 4 * channel, 0);
      write_setting(8'd66 + 4 * channel, 32'h31415926 + channel);
      write_setting(8'd67 + 4 * channel, 1);
      settings_slot = 8'd32 + 2 * channel;
      #1;
      if (settings_readback != {32'h31415926 + channel, 32'd0})
        $fatal(1, "configuration failed");
    end
    repeat (40) @(negedge bus_clk);
    lease = 1;
    wait (packets == CHANNELS * BLOCKS);
    @(negedge bus_clk);
    lease = 0;
    wait (!busy);
    repeat (100) @(negedge bus_clk);
    if (packets != CHANNELS * BLOCKS || busy) $fatal(1, "unexpected trailing report");
    $display("C2NB_RADIO_PASS");
    $finish;
  end
endmodule
