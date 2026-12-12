`timescale 1ns/1ps
module b210_pps_auto_tb;
  reg bus_clk = 0, radio_clk = 0, rst = 1, automatic_pps = 0;
  always #5 bus_clk = ~bus_clk;
  initial begin
    #2;
    forever #5 radio_clk = ~radio_clk;
  end
  reg gps = 0, ext = 0;
  reg gps_present = 0, ext_present = 1;
  integer gps_phase = 0, ext_phase = 0, cycle = 0;
  always @(negedge radio_clk) begin
    cycle = cycle + 1;
    gps = gps_present && (cycle + gps_phase) % 100 < 20;
    ext = ext_present && (cycle + ext_phase) % 100 < 20;
  end

  wire selected_pps;
  wire [1:0] source;
  wire [2:0] status;
  b210_pps #(.INTERNAL_CLOCK_HZ(100)) dut
    (.bus_clk(bus_clk), .bus_rst(rst), .requested_source(2'd2),
     .radio_clk(radio_clk), .radio_rst(rst), .gps_pps(gps), .external_pps(ext),
     .auto_enable(automatic_pps), .auto_status(status),
     .selected_pps(selected_pps), .active_source(source), .health_words());

  wire [63:0] last_time;
  reg [63:0] previous_time = 0;
  integer captured_output_ns = 0, captured_source = 3;
  timekeeper_legacy timekeeper
    (.clk(radio_clk), .reset(rst), .pps(selected_pps), .sync_in(1'b0), .strobe(1'b1),
     .set_stb(1'b0), .set_addr(8'd0), .set_data(32'd0),
     .vita_time_lastpps(last_time), .vita_time(), .sync_out());
  always @(posedge gps) $display("PPS_INPUT 0 %0d", $time);
  always @(posedge ext) $display("PPS_INPUT 1 %0d", $time);
  always @(negedge radio_clk)
    if (!rst && last_time != previous_time) begin
      if (captured_source < 2)
        $display("PPS_OUTPUT %0d %0d %0d", captured_source, captured_output_ns, last_time);
      previous_time = last_time;
    end

  integer last_edge = -1000, gps_forwarded = 0, ext_forwarded = 0;
  reg previous_pps = 0;
  reg [1:0] before_source;
  reg [2:0] before_edges;
  always @(posedge radio_clk) begin
    before_source = source;
    before_edges = dut.source_rise;
    #1;
    if (selected_pps && !previous_pps) begin
      if (before_source == 3 || !before_edges[before_source])
        $fatal(1, "Phantom PPS output");
      if (automatic_pps) begin
        if (cycle - last_edge < 75) $fatal(1, "Double PPS during handoff");
        case (before_source)
          0: gps_forwarded = gps_forwarded + 1;
          1: ext_forwarded = ext_forwarded + 1;
          default: $fatal(1, "Automatic policy selected an unrelated source");
        endcase
      end
      captured_source = before_source;
      captured_output_ns = $time - 1;
      last_edge = cycle;
    end
    previous_pps = selected_pps;
  end

  task settle(input integer length);
    repeat (length) @(posedge radio_clk);
    #3;
  endtask
  task check(input [1:0] expected_source, input [2:0] expected_status);
    if (source !== expected_source || status !== expected_status)
      $fatal(1, "Expected source/status %0d/%b, got %0d/%b",
             expected_source, expected_status, source, status);
  endtask

  integer before_bad_edge;
  initial begin
    settle(10);
    rst = 0;
    settle(35);
    check(2, 0);
    automatic_pps = 1;
    settle(200);
    check(3, 1);
    settle(410);
    check(1, 3'b101);
    if (ext_forwarded < 2) $fatal(1, "Missing healthy external pulses");

    gps_present = 1; // GNSS and external rising edges coincide.
    settle(180);
    check(1, 3'b101);
    settle(270);
    check(0, 3'b111);
    if (gps_forwarded < 1) $fatal(1, "GNSS did not take priority");

    gps_present = 0;
    settle(260);
    check(1, 3'b101);
    gps_phase = 42;
    gps_present = 1;
    settle(460);
    check(0, 3'b111);

    // Move the next GNSS edge 18 clocks early. An invalid interval
    // from the formerly healthy source must not reach the timekeeper.
    @(posedge gps);
    settle(24);
    before_bad_edge = gps_forwarded;
    gps_phase = 60;
    settle(70);
    check(1, 3'b101);
    if (gps_forwarded != before_bad_edge)
      $fatal(1, "Out-of-range GNSS edge reached the timekeeper");

    ext_present = 0;
    gps_present = 0;
    settle(265);
    check(3, 1);
    if (selected_pps) $fatal(1, "None must hold PPS low");
    automatic_pps = 0;
    settle(10);
    check(2, 0);
    $display("PPS_CAPTURE_END %0d", $time);
    $display("B210_PPS_AUTO_PASS");
    $finish;
  end
endmodule
