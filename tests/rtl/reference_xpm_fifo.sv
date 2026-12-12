// Simulation adapter for exercising an AMD FIFO macro with the AXI scoreboard.
module reference_xpm_fifo #(parameter WIDTH = 65, SIZE = 11) (
    input wire reset, i_aclk, o_aclk,
    input wire [WIDTH-1:0] i_tdata,
    input wire i_tvalid, o_tready,
    output wire [WIDTH-1:0] o_tdata,
    output wire i_tready, o_tvalid
);
  wire full, empty, wr_rst_busy, rd_rst_busy;
  assign i_tready = !reset && !wr_rst_busy && !full;
  assign o_tvalid = !reset && !rd_rst_busy && !empty;

  xpm_fifo_async #(
      .FIFO_MEMORY_TYPE(SIZE == 0 ? "distributed" : "block"),
      .FIFO_WRITE_DEPTH(SIZE == 0 ? 16 : 2**SIZE),
      .WRITE_DATA_WIDTH(WIDTH), .READ_DATA_WIDTH(WIDTH),
      .READ_MODE("fwft"), .FIFO_READ_LATENCY(0),
      .CDC_SYNC_STAGES(2), .USE_ADV_FEATURES("0000")
  ) fifo (
      .rst(reset), .wr_clk(i_aclk), .rd_clk(o_aclk),
      .din(i_tdata), .dout(o_tdata),
      .wr_en(i_tvalid && i_tready), .rd_en(o_tvalid && o_tready),
      .full(full), .empty(empty), .wr_rst_busy(wr_rst_busy), .rd_rst_busy(rd_rst_busy),
      .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
  );
endmodule
