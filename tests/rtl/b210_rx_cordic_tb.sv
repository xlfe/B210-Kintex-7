`timescale 1ns/1ps
module b210_rx_cordic_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg rx_cordic_round = 0;
  reg [24:0] input_i = 0, input_q = 0;
  wire [31:0] sample;
  wire strobe;

  ddc_chain #(.NEW_HB_DECIM(1), .DEVICE("7SERIES")) dut (
    .clk(clk), .rst(1'b0), .clr(1'b0), .set_stb(1'b0), .set_addr(8'b0),
    .set_data(32'b0), .rx_fe_i(24'b0), .rx_fe_q(24'b0), .sample(sample),
    .run(1'b0), .rx_cic_round(1'b0), .rx_cordic_round(rx_cordic_round), .rx_prescale_round(1'b0), .rx_output_round(1'b0),
    .strobe(strobe), .debug()
  );

  task test_codes(input [24:0] value_i, value_q, input mode,
                  input [23:0] expect_i, expect_q);
    reg [23:0] previous_i, previous_q;
    @(negedge clk);
    previous_i = dut.i_cordic_pipe;
    previous_q = dut.q_cordic_pipe;
    input_i = value_i;
    input_q = value_q;
    rx_cordic_round = mode;
    #1;
    if (dut.i_cordic_pipe !== previous_i || dut.q_cordic_pipe !== previous_q)
      $fatal(1, "CORDIC width reduction bypassed the existing register");
    @(posedge clk);
    #1;
    if (dut.i_cordic_pipe !== expect_i || dut.q_cordic_pipe !== expect_q)
      $fatal(1, "CORDIC width reduction mismatch mode=%0d I=%h Q=%h",
             mode, dut.i_cordic_pipe, dut.q_cordic_pipe);
  endtask

  initial begin
    force dut.i_cordic = input_i;
    force dut.q_cordic = input_q;
    test_codes(25'd3, -25'sd1, 0, 24'd1, -24'sd1);
    test_codes(25'd3, -25'sd1, 1, 24'd2, 24'd0);
    test_codes(25'd5, -25'sd3, 1, 24'd2, -24'sd2);
    test_codes(25'd4, -25'sd4, 1, 24'd2, -24'sd2);
    test_codes(25'h0ffffff, 25'h1000000, 1, 24'h7fffff, 24'h800000);
    test_codes(25'h0fffffd, 25'h1000001, 1, 24'h7ffffe, 24'h800000);
    test_codes(25'h0fffffb, 25'h1000003, 1, 24'h7ffffe, 24'h800002);
    test_codes(25'h0fffffb, 25'h1000003, 0, 24'h7ffffd, 24'h800001);
    $display("RX_CORDIC_REDUCTION_PASS");
    $finish;
  end
endmodule
