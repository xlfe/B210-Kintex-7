`timescale 1ns/1ps
module b210_rx_prescale_tb;
  reg clk = 0;
  always #5 clk = !clk;
  reg rx_prescale_round = 0, valid = 0;
  reg [23:0] input_i = 0, input_q = 0;

  ddc_chain #(.NEW_HB_DECIM(1), .DEVICE("7SERIES")) dut (
    .clk(clk), .rst(1'b0), .clr(1'b0), .set_stb(1'b0), .set_addr(8'b0),
    .set_data(32'b0), .rx_fe_i(24'b0), .rx_fe_q(24'b0), .sample(),
    .run(1'b0), .rx_cic_round(1'b0), .rx_cordic_round(1'b0),
    .rx_prescale_round(rx_prescale_round), .rx_output_round(1'b0), .strobe(), .debug()
  );

  task check_sample(input [23:0] i, q, input mode, enable,
                    input [17:0] expected_i, expected_q);
    reg [17:0] previous_i, previous_q;
    @(negedge clk);
    previous_i = dut.new_hb.i_unscaled_clip;
    previous_q = dut.new_hb.q_unscaled_clip;
    input_i = i;
    input_q = q;
    rx_prescale_round = mode;
    valid = enable;
    #1;
    if (dut.new_hb.i_unscaled_clip !== previous_i ||
        dut.new_hb.q_unscaled_clip !== previous_q)
      $fatal(1, "Pre-scaler output changed before the register edge");
    @(posedge clk);
    #1;
    if (dut.new_hb.i_unscaled_clip !== expected_i ||
        dut.new_hb.q_unscaled_clip !== expected_q ||
        dut.new_hb.strobe_unscaled_clip !== enable)
      $fatal(1, "mode=%b I=%h Q=%h strobe=%b expected=%h/%h/%b", mode, dut.new_hb.i_unscaled_clip, dut.new_hb.q_unscaled_clip, dut.new_hb.strobe_unscaled_clip, expected_i, expected_q, enable);
  endtask

  initial begin
    force dut.new_hb.i_unscaled = input_i;
    force dut.new_hb.q_unscaled = input_q;
    force dut.new_hb.strobe_unscaled = valid;
    // The existing floating reset pin is tied low by synthesis.
    force dut.new_hb.unscaled_clip_i.reset = 1'b0;
    check_sample(24'd80, -24'sd48, 0, 1, 18'd3, -18'sd1);
    check_sample(24'd80, -24'sd48, 1, 1, 18'd2, -18'sd2);
    check_sample(24'd81, -24'sd47, 1, 1, 18'd3, -18'sd1);
    check_sample(24'd79, -24'sd49, 1, 1, 18'd2, -18'sd2);
    check_sample(24'h7fffff, 24'h800000, 1, 1, 18'h1ffff, 18'h20000);
    // The inherited unsized STROBED override still clocks invalid data.
    check_sample(24'd0, 24'd0, 1, 0, 18'd0, 18'd0);
    check_sample(24'd0, 24'd0, 0, 1, 18'd0, 18'd0);
    $display("RX_PRESCALE_REDUCTION_PASS");
    $finish;
  end
endmodule
