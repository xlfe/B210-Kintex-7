// Stage contiguous samples before publishing a complete asynchronous block.
module b210_narrowband_block_fifo (
  input wire radio_clk,
  input wire radio_reset,
  input wire enabled,
  input wire seal,
  output wire seal_ready,
  input wire in_valid,
  input wire [31:0] in_iq,
  input wire [63:0] in_tick,
  input wire [31:0] in_epoch,
  input wire [7:0] in_decimation,
  output reg [31:0] dropped_samples,

  input wire bus_clk,
  input wire bus_reset,
  output wire block_valid,
  output wire block_barrier,
  input wire block_ready,
  output wire [31:0] block_sequence, block_epoch, block_dropped,
  output wire [63:0] block_tick,
  output wire [7:0] block_decimation,
  output wire iq_valid,
  input wire iq_ready,
  output wire [63:0] iq_pair
);
  wire data_full, data_reserved, data_empty, data_wr_busy, data_rd_busy;
  wire desc_full, desc_empty, desc_wr_busy, desc_rd_busy;
  reg [31:0] next_sequence, head_epoch;
  reg [63:0] head_tick, expected_tick;
  reg [7:0] head_decimation;
  reg [31:0] even_sample;
  reg [7:0] count;
  reg fill_bank, copying;
  reg [6:0] copy_index;
  reg [167:0] copy_descriptor;
  (* ram_style = "distributed" *) reg [63:0] staging [0:255];

  wire broken = count != 0 && (in_epoch != head_epoch ||
                in_tick != expected_tick || in_decimation != head_decimation);
  wire finish = in_valid && enabled && !broken && (&count);
  wire admit = finish && !copying && !data_full && !data_reserved &&
               !data_wr_busy && !desc_full && !desc_wr_busy;
  wire copy_pair = !radio_reset && copying && !data_full && !data_wr_busy;
  wire copy_last = copy_pair && (&copy_index);
  assign seal_ready = !radio_reset && !enabled && !copying && !desc_full && !desc_wr_busy;
  wire write_seal = seal && seal_ready;
  wire [63:0] copy_data = staging[{!fill_bank, copy_index}];

  function [31:0] add_drops(input [31:0] previous, input [8:0] delta);
    reg [32:0] sum;
    begin
      sum = {1'b0, previous} + {24'd0, delta};
      add_drops = sum[32] ? 32'hffffffff : sum[31:0];
    end
  endfunction

  always @(posedge radio_clk) begin
    if (radio_reset) begin
      dropped_samples <= 0;
      next_sequence <= 0;
      count <= 0;
      fill_bank <= 0;
      copying <= 0;
      copy_index <= 0;
    end else begin
      if (!enabled) begin
        if (count != 0)
          dropped_samples <= add_drops(dropped_samples, {1'b0, count});
        count <= 0;
      end else if (in_valid) begin
        expected_tick <= in_tick + {56'd0, in_decimation};
        if (count == 0 || broken) begin
          head_tick <= in_tick;
          head_epoch <= in_epoch;
          head_decimation <= in_decimation;
          even_sample <= in_iq;
          count <= 1;
          if (broken)
            dropped_samples <= add_drops(dropped_samples, {1'b0, count});
        end else begin
          if (!count[0])
            even_sample <= in_iq;
          count <= count + 1'b1;
        end
        if (finish) begin
          next_sequence <= next_sequence + 1'b1;
          if (!admit)
            dropped_samples <= add_drops(dropped_samples, 9'd256);
        end
      end

      if (admit) begin
        copy_descriptor <= {next_sequence, head_epoch, dropped_samples, head_tick, head_decimation};
        copy_index <= 0;
        copying <= 1;
        fill_bank <= !fill_bank;
      end else if (copy_pair) begin
        copy_index <= copy_index + 1'b1;
        if (copy_last)
          copying <= 0;
      end
    end

    if (!radio_reset && enabled && in_valid && !broken && count[0])
      staging[{fill_bank, count[7:1]}] <= {even_sample, in_iq};
  end

  assign block_valid = !desc_empty && !desc_rd_busy && !bus_reset;
  assign iq_valid = !data_empty && !data_rd_busy && !bus_reset;

  xpm_fifo_async #(
    .FIFO_MEMORY_TYPE("block"), .FIFO_WRITE_DEPTH(512),
    .WRITE_DATA_WIDTH(64), .READ_DATA_WIDTH(64),
    .PROG_FULL_THRESH(376), .USE_ADV_FEATURES("0002"),
    .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .CDC_SYNC_STAGES(2)
  ) samples (
    .rst(radio_reset), .wr_clk(radio_clk), .rd_clk(bus_clk),
    .din(copy_data), .dout(iq_pair), .wr_en(copy_pair), .rd_en(iq_valid && iq_ready),
    .full(data_full), .prog_full(data_reserved), .empty(data_empty),
    .wr_rst_busy(data_wr_busy), .rd_rst_busy(data_rd_busy),
    .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
  );

  xpm_fifo_async #(
    .FIFO_MEMORY_TYPE("distributed"), .FIFO_WRITE_DEPTH(16),
    .WRITE_DATA_WIDTH(169), .READ_DATA_WIDTH(169),
    .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .CDC_SYNC_STAGES(2),
    .USE_ADV_FEATURES("0000")
  ) descriptions (
    .rst(radio_reset), .wr_clk(radio_clk), .rd_clk(bus_clk),
    .din({write_seal, copy_descriptor}),
    .dout({block_barrier, block_sequence, block_epoch, block_dropped, block_tick, block_decimation}),
    .wr_en(copy_last || write_seal), .rd_en(block_valid && block_ready),
    .full(desc_full), .empty(desc_empty), .wr_rst_busy(desc_wr_busy), .rd_rst_busy(desc_rd_busy),
    .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
  );
endmodule
