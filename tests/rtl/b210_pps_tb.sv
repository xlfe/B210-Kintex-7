`timescale 1ns/1ps
module b210_pps_tb;
  reg bus_clk = 0, radio_clk = 0, rst = 1;
  always #5 bus_clk = ~bus_clk;
  always #7 radio_clk = ~radio_clk;
  reg gps = 1, external_pps = 0;
  reg [1:0] request = 0;
  wire selected_pps;
  wire [1:0] source;
  wire [383:0] health;
  integer selected_edges = 0;
  always @(posedge selected_pps) selected_edges = selected_edges + 1;

  b210_pps #(.INTERNAL_CLOCK_HZ(400)) dut
    (.bus_clk(bus_clk), .bus_rst(rst), .requested_source(request),
     .radio_clk(radio_clk), .radio_rst(rst), .gps_pps(gps), .external_pps(external_pps),
     .auto_enable(1'b0), .auto_status(), .selected_pps(selected_pps), .active_source(source), .health_words(health));

  reg set_stb = 0;
  reg [7:0] set_addr = 0;
  reg [31:0] set_data = 0;
  wire [63:0] last_pps, other_last_pps;
  reg [63:0] previous_last_pps = 0;
  integer timekeeper_edges = 0;
  timekeeper_legacy timekeeper
    (.clk(radio_clk), .reset(rst), .pps(selected_pps), .sync_in(1'b0), .strobe(1'b1),
     .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
     .vita_time_lastpps(last_pps), .vita_time(), .sync_out());
  timekeeper_legacy other_timekeeper
    (.clk(radio_clk), .reset(rst), .pps(selected_pps), .sync_in(1'b0), .strobe(1'b1),
     .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
     .vita_time_lastpps(other_last_pps), .vita_time(), .sync_out());
  always @(posedge radio_clk) begin
    if (!rst && last_pps !== other_last_pps)
      $fatal(1, "Radio timekeepers latched different PPS times");
    if (!rst && last_pps != previous_last_pps)
      timekeeper_edges <= timekeeper_edges + 1;
    previous_last_pps <= last_pps;
  end

  task write_time(input [7:0] address, input [31:0] value);
    @(negedge radio_clk);
    set_stb = 1;
    set_addr = address;
    set_data = value;
    @(negedge radio_clk);
    set_stb = 0;
  endtask

  task ticks(input integer length);
    repeat (length) @(negedge radio_clk);
  endtask

  task select_source(input [1:0] wanted);
    @(negedge bus_clk);
    request = wanted;
    ticks(8);
    if (source !== wanted)
      $fatal(1, "Expected PPS source %0d, got %0d", wanted, source);
  endtask

  task counts(input int gps_count, input int ext_count, input int output_count);
    if (health[63:32] !== gps_count || health[191:160] !== ext_count
        || selected_edges != output_count || timekeeper_edges != output_count)
      $fatal(1, "Unexpected GPS, ext or output count: %0d, %0d, %0d",
             health[63:32], health[191:160], selected_edges);
  endtask

  initial begin
    ticks(6);
    rst = 0;
    ticks(12);
    counts(0, 0, 0); // A high input at reset is not a PPS edge.
    if (health[95:64] !== 32'hffffffff) $fatal(1, "Unknown initial age");

    gps = 0;
    ticks(8);
    gps = 1;
    ticks(8);
    counts(1, 0, 1);
    if (!selected_pps) $fatal(1, "PPS pulse width not preserved");
    gps = 0;
    ticks(8);
    gps = 1;
    ticks(8);
    counts(2, 0, 2);
    if (health[31:0] !== 16) $fatal(1, "GPS period is not 16 radio clocks");
    if (health[95:64] !== 5) $fatal(1, "GPS age is not five radio clocks");

    external_pps = 1;
    ticks(8);
    counts(2, 1, 2);
    select_source(1);
    force dut.source_request_sync = 4'b0110;
    ticks(3);
    if (source != 1) $fatal(1, "An invalid one-hot request changed selection");
    release dut.source_request_sync;
    counts(2, 1, 2); // Selecting a source held high must not create an edge.
    external_pps = 0;
    ticks(8);
    external_pps = 1;
    ticks(8);
    counts(2, 2, 3);

    write_time(0, 32'h00000001);
    write_time(1, 32'h23456789);
    write_time(2, 32'd2); // set_time_next_pps
    external_pps = 0;
    gps = 0;
    ticks(8);
    gps = 1;
    ticks(8);
    counts(3, 2, 3); // External source absent, GNSS continues in the background.
    ticks(45);
    if (health[223:192] <= health[159:128])
      $fatal(1, "External age did not grow beyond its last period");
    external_pps = 1;
    ticks(8);
    counts(3, 3, 4);
    if (last_pps !== 64'h0000000123456789)
      $fatal(1, "Timed update did not latch on the selected PPS");

    select_source(3);
    ticks(500);
    counts(3, 3, 4);
    if (selected_pps) $fatal(1, "None mode must stay low");
    if (health[319:288] < 2 || health[287:256] < 285 || health[287:256] > 286)
      $fatal(1, "Internal period must be 285 or 286 radio clocks");

    select_source(2);
    ticks(750);
    if (selected_edges < 6 || selected_edges > 7)
      $fatal(1, "Internal mode did not forward consecutive generator pulses");
    $display("B210_PPS_PASS");
    $finish;
  end
endmodule
