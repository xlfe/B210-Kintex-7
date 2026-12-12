`timescale 1ns/1ps
module b210_adc_monitor_tb;
  reg clk = 0, rst = 1, configure = 0;
  always #5 clk = ~clk;
  reg [11:0] sample_i = 0, sample_q = 0;
  reg [31:0] command = 0;
  wire [63:0] status, clips, peaks;
  b210_adc_monitor #(.COUNTER_WIDTH(3)) dut (.*);

  task configure_for(input [31:0] value);
    configure = 1;
    command = value;
    @(negedge clk);
    configure = 0;
  endtask

  task drive(input [11:0] i_value, input [11:0] q_value);
    sample_i = i_value;
    sample_q = q_value;
    @(negedge clk);
  endtask

  task check_words(input [63:0] wanted_status, wanted_clips, wanted_peaks);
    if (status !== wanted_status || clips !== wanted_clips || peaks !== wanted_peaks)
      $fatal(1, "Unexpected ADC state: %h %h %h", status, clips, peaks);
  endtask

  initial begin
    repeat (2) @(negedge clk);
    rst = 0;
    repeat (4) drive(12'h800, 12'h7ff);
    configure_for(3);
    check_words(64'h0000000100000002, 0, 0);

    configure_for(1);
    drive(12'h800, 12'h001); // Signed minimum is a magnitude of 2048.
    drive(12'h002, 12'h7ff);
    drive(12'h7fe, 12'h801); // Next-to-rail codes do not clip.
    drive(12'h7ff, 12'hffb);
    configure_for(0);
    configure_for(3);
    check_words(64'h000000020000000e, 64'h0000000100000002, 64'h00000004007ff800);

    configure_for(2);
    if (status[1:0] !== 2'b00) $fatal(1, "Clear did not invalidate snapshot");
    configure_for(1);
    repeat (12) drive(12'h7ff, 12'h800);
    configure_for(3);
    check_words(64'h000000030000007f, 64'h0000000700000007, 64'h00000007008007ff);
    drive(12'h000, 12'h000);
    check_words(64'h000000030000007f, 64'h0000000700000007, 64'h00000007008007ff);
    configure_for(2);
    if (status[1:0] !== 2'b01) $fatal(1, "Clear disabled the monitor");
    drive(12'hfff, 12'h001);
    configure_for(0);
    configure_for(3);
    check_words(64'h0000000400000002, 0, 64'h0000000100001001);

    rst = 1;
    @(negedge clk);
    check_words(0, 0, 0);
    $display("B210_ADC_MONITOR_PASS");
    $finish;
  end
endmodule
