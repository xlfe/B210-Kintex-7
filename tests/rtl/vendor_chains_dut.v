// Wrapper for simulating the vendor's selected 7-series DDC and DUC paths.
module vendor_chains_dut (
  input clk, rst, run, set_stb,
  input [7:0] set_addr,
  input [31:0] set_data, tx_sample,
  input [23:0] rx_i, rx_q,
  output [31:0] rx_sample,
  output [23:0] tx_i, tx_q,
  output rx_strobe, tx_strobe
);
  ddc_chain #(.BASE(0), .NEW_HB_DECIM(1), .DEVICE("7SERIES")) ddc (
    .clk(clk), .rst(rst), .clr(1'b0), .set_stb(set_stb), .set_addr(set_addr),
    .set_data(set_data), .rx_fe_i(rx_i), .rx_fe_q(rx_q), .sample(rx_sample),
    .run(run), .strobe(rx_strobe), .debug()
  );
  duc_chain #(.BASE(8), .NEW_HB_INTERP(1), .DEVICE("7SERIES")) duc (
    .clk(clk), .rst(rst), .clr(1'b0), .set_stb(set_stb), .set_addr(set_addr),
    .set_data(set_data), .tx_fe_i(tx_i), .tx_fe_q(tx_q), .sample(tx_sample),
    .run(run), .strobe(tx_strobe), .debug()
  );

endmodule
