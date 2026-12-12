`timescale 1ns/1ps

module vendor_pps_tb;
  reg clk = 0;
  reg rst_n = 0;
  reg gps_pps = 0, ext_pps = 0;
  wire pps_out;
  pps_switch dut (.*);

  always #5 clk = ~clk;

  always @(posedge gps_pps) $display("EDGE %0d gnss", $time);
  always @(posedge ext_pps) $display("EDGE %0d external", $time);
  always @(posedge pps_out) $display("EDGE %0d selected_output", $time);
  always @(dut.active_pps_source) begin
    if (rst_n)
      $display("SELECT %0d %s", $time, dut.active_pps_source ? "external" : "gnss");
  end

  initial begin
    $timeformat(-9, 0, "", 0);
    #12 rst_n = 1;
    $display("SELECT 12 gnss");

    // Both sources have a 200 ns period. Their first two pulses are
    // offset by 100 ns. The third pair is coincident.
    fork
      begin
        #8 gps_pps = 1;
        #40 gps_pps = 0;
        #160 gps_pps = 1;
        #40 gps_pps = 0;
        #160 gps_pps = 1;
        #40 gps_pps = 0;
      end
      begin
        #108 ext_pps = 1;
        #40 ext_pps = 0;
        #160 ext_pps = 1;
        #40 ext_pps = 0;
        #60 ext_pps = 1;
        #40 ext_pps = 0;
      end
    join
    #30;
    $finish;
  end
endmodule
