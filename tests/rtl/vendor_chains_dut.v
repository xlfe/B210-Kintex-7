// Wrapper for simulating the vendor's selected 7-series DDC and DUC paths.
module vendor_chains_dut (
  input clk, rst, run, set_stb, rx_cic_round, tx_cic_round, rx_cordic_round, rx_prescale_round, rx_output_round,
  input cic_compensation_enable,
  output cic_compensation_active,
  input wideband_enable,
  output wideband_active,
  input [7:0] set_addr,
  input [31:0] set_data, tx_sample,
  input [23:0] rx_i, rx_q,
  output [31:0] rx_sample,
  output [23:0] tx_i, tx_q,
  output [15:0] dac_vendor_i, dac_vendor_q, dac_rne_i, dac_rne_q,
  output rx_strobe, tx_strobe
);
  ddc_chain #(.BASE(0), .NEW_HB_DECIM(1), .DEVICE("7SERIES"), .CIC_COMPENSATION(1), .WIDEBAND_RX(1)) ddc (
    .clk(clk), .rst(rst), .clr(1'b0), .set_stb(set_stb), .set_addr(set_addr),
    .set_data(set_data), .rx_fe_i(rx_i), .rx_fe_q(rx_q), .sample(rx_sample),
    .run(run), .cic_compensation_enable(cic_compensation_enable),
    .cic_compensation_active(cic_compensation_active),
    .wideband_enable(wideband_enable), .wideband_active(wideband_active), .rx_cic_round(rx_cic_round), .rx_cordic_round(rx_cordic_round), .rx_prescale_round(rx_prescale_round), .rx_output_round(rx_output_round), .strobe(rx_strobe), .debug()
  );
  duc_chain #(.BASE(8), .NEW_HB_INTERP(1), .DEVICE("7SERIES")) duc (
    .clk(clk), .rst(rst), .clr(1'b0), .set_stb(set_stb), .set_addr(set_addr),
    .set_data(set_data), .tx_fe_i(tx_i), .tx_fe_q(tx_q), .sample(tx_sample),
    .run(run), .tx_cic_round(tx_cic_round), .strobe(tx_strobe), .debug()
  );

  localparam [15:0] IDLE_I = 16'h55aa, IDLE_Q = 16'haa55;
  b210_tx_dac_output vi(clk, run, 1'b0, tx_i, IDLE_I, dac_vendor_i);
  b210_tx_dac_output vq(clk, run, 1'b0, tx_q, IDLE_Q, dac_vendor_q);
  b210_tx_dac_output ri(clk, run, 1'b1, tx_i, IDLE_I, dac_rne_i);
  b210_tx_dac_output rq(clk, run, 1'b1, tx_q, IDLE_Q, dac_rne_q);

endmodule
