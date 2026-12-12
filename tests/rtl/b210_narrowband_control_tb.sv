`timescale 1ns/1ps
module b210_narrowband_control_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg reset = 1, write = 0;
  reg [7:0] address = 0, slot = 32;
  reg [31:0] value = 0;
  wire [255:0] dropped = {32'd73, 224'd0};
  wire [255:0] phase_step, phase_seed, epoch;
  wire [63:0] readback, identity;
  wire [7:0] configure, enable;
  wire [15:0] rate;
  integer commits = 0;
  reg [7:0] identity_slot = 1;

  b210_narrowband_control dut (.*);
  b210_extension_readback #(.NARROWBAND(1), .SPECTRUM(1)) abi
    (.slot(identity_slot), .value(identity));

  always @(posedge clk)
    if (configure != 0) commits <= commits + 1;

  task write_register(input [7:0] target, input [31:0] data);
    begin
      @(negedge clk);
      address = target;
      value = data;
      write = 1;
      @(negedge clk);
      write = 0;
    end
  endtask

  initial begin
    repeat (2) @(negedge clk);
    reset = 0;
    if (identity != 64'h4232314b0001000f) $fatal(1, "incorrect ABI");
    identity_slot = 2;
    #1;
    if (identity != 64'hc001) $fatal(1, "incorrect capability bits");
    if (readback != 0 || enable != 0) $fatal(1, "receiver enabled at reset");

    write_register(92, 32'hfcde1234);
    write_register(93, 32'h01234567);
    write_register(94, 32'h76543210);
    slot = 46;
    #1;
    if (readback != 0 || commits != 0) $fatal(1, "staging changed active configuration");
    write_register(95, 3);
    if (enable != 8'h80 || rate[15:14] != 1 || readback != 64'h76543210fcde1234 ||
        phase_seed[255:224] != 32'h01234567) $fatal(1, "receiver seven commit failed");
    slot = 47;
    #1;
    if (readback != {32'd73, 32'd3}) $fatal(1, "status readback");

    write_register(64, 32'h80000000);
    write_register(67, 1);
    write_register(67, 7);
    write_register(67, 8);
    if (commits != 1 || enable != 8'h80) $fatal(1, "invalid commit was accepted");
    write_register(64, 32'h7b6db6db);
    write_register(67, 1);
    if (commits != 2 || enable != 8'h81) $fatal(1, "valid receive edge was rejected");
    write_register(95, 0);
    if (enable != 8'h01) $fatal(1, "disable modified another receiver");
    $display("C2NB_CONTROL_PASS");
    $finish;
  end
endmodule
