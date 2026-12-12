// SPDX-License-Identifier: LGPL-3.0-or-later
// Reserve a complete report at bin zero. All bins are written before its
// descriptor is published. The producer has no ready input.
module b210_spectrum_report_fifo (
    input wire reset,
    input wire radio_clk, enabled,
    input wire in_valid,
    input wire [9:0] in_bin,
    input wire [37:0] in_mean, in_peak,
    input wire [97:0] in_meta,
    output reg [31:0] dropped,
    output reg fault,

    input wire bus_clk, bus_reset,
    output wire report_valid,
    input wire report_ready,
    output wire [97:0] report_meta,
    output wire [31:0] report_sequence, report_dropped,
    output wire bin_valid,
    input wire bin_ready,
    output wire [37:0] bin_mean, bin_peak
);
    wire data_full, data_almost_reserved, data_empty, data_wr_busy, data_rd_busy;
    wire description_full, description_empty, description_wr_busy, description_rd_busy;
    reg [31:0] sequence_number;
    reg [161:0] description;
    reg capturing;
    wire starts = in_bin == 0;
    wire attempt = !reset && enabled && in_valid && starts;
    wire admit = attempt && !data_full && !data_almost_reserved && !data_wr_busy &&
                 !description_full && !description_wr_busy;
    wire write_bin = !reset && in_valid && (starts ? admit : capturing);
    wire finish = write_bin && (&in_bin);

    assign report_valid = !description_empty && !description_rd_busy && !bus_reset;
    assign bin_valid = !data_empty && !data_rd_busy && !bus_reset;

    always @(posedge radio_clk)
        if (reset || data_wr_busy || description_wr_busy) begin
            dropped <= 0;
            fault <= 0;
            sequence_number <= 0;
            capturing <= 0;
        end else begin
            if (starts && in_valid) begin
                capturing <= admit;
                if (admit)
                    description <= {in_meta, sequence_number, dropped};
                if (attempt) begin
                    sequence_number <= sequence_number + 1'b1;
                    if (!admit && !(&dropped))
                        dropped <= dropped + 1'b1;
                end
            end
            if (finish)
                capturing <= 0;
            if ((write_bin && data_full) || (finish && description_full))
                fault <= 1;
        end

    xpm_fifo_async #(
        .FIFO_MEMORY_TYPE("block"), .FIFO_WRITE_DEPTH(2048),
        .WRITE_DATA_WIDTH(76), .READ_DATA_WIDTH(76),
        // Reserve a complete report with margin for flag latency.
        .PROG_FULL_THRESH(1016), .USE_ADV_FEATURES("0002"),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .CDC_SYNC_STAGES(2)
    ) powers (
        .rst(reset), .wr_clk(radio_clk), .rd_clk(bus_clk),
        .din({in_mean, in_peak}), .dout({bin_mean, bin_peak}),
        .wr_en(write_bin), .rd_en(bin_valid && bin_ready),
        .full(data_full), .prog_full(data_almost_reserved), .empty(data_empty),
        .wr_rst_busy(data_wr_busy), .rd_rst_busy(data_rd_busy),
        .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
    );

    xpm_fifo_async #(
        .FIFO_MEMORY_TYPE("distributed"), .FIFO_WRITE_DEPTH(16),
        .WRITE_DATA_WIDTH(162), .READ_DATA_WIDTH(162),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .CDC_SYNC_STAGES(2),
        .USE_ADV_FEATURES("0000")
    ) descriptions (
        .rst(reset), .wr_clk(radio_clk), .rd_clk(bus_clk),
        .din(description), .dout({report_meta, report_sequence, report_dropped}),
        .wr_en(finish), .rd_en(report_valid && report_ready),
        .full(description_full), .empty(description_empty),
        .wr_rst_busy(description_wr_busy), .rd_rst_busy(description_rd_busy),
        .sleep(1'b0), .injectsbiterr(1'b0), .injectdbiterr(1'b0)
    );
endmodule
