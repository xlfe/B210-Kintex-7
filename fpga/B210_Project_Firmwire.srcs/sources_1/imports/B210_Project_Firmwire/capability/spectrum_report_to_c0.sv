// SPDX-License-Identifier: LGPL-3.0-or-later
// Metadata precedes the codes of each report in one ordered FIFO.
// Assert both domain resets for the same stream flush.
module capability_spectrum_report_to_c0 #(
    parameter [31:0] SID = 32'h000000c0,
    parameter [31:0] INITIAL_SEQUENCE = 0
)(
    input wire radio_clk, bus_clk, radio_reset, bus_reset,
    input wire report_valid,
    output wire report_ready,
    input wire [63:0] tick_in,
    input wire [31:0] report_in, epoch_in, requested_in, effective_in, dropped_in,
    input wire signed [25:0] mean_offset_in, peak_offset_in,
    input wire [15:0] averages_in,
    input wire channel_in,
    input wire [1:0] fft_in, zoom_in,
    input wire hann_in, wide_in, peak_in, clipped_in,
    input wire code_valid,
    output wire code_ready,
    input wire [15:0] code_in,
    output wire report_done,
    output wire [63:0] c0_tdata,
    output wire c0_tvalid, c0_tlast,
    input wire c0_tready
);
    wire [300:0] metadata = {tick_in, report_in, epoch_in, requested_in,
        effective_in, dropped_in, mean_offset_in, peak_offset_in, averages_in,
        channel_in, fft_in, zoom_in, hann_in, wide_in, peak_in, clipped_in};
    wire fifo_ready, bus_valid, bus_report_ready, bus_code_ready;
    wire [301:0] bus_event;
    wire is_report = bus_event[301];
    assign report_ready = fifo_ready;
    assign code_ready = fifo_ready && !report_valid;

    capability_window_event_cdc #(.EVENT_WIDTH(302)) crossing (
        .reset(radio_reset), .bus_reset(bus_reset), .radio_clk(radio_clk), .bus_clk(bus_clk),
        .radio_valid(report_valid || code_valid), .radio_ready(fifo_ready),
        .radio_event(report_valid ? {1'b1, metadata} : {286'b0, code_in}),
        .bus_valid(bus_valid), .bus_ready(is_report ? bus_report_ready : bus_code_ready),
        .bus_event(bus_event)
    );

    wire [63:0] tick;
    wire [31:0] number, epoch, requested, effective, dropped;
    wire [25:0] mean_offset, peak_offset;
    wire [15:0] averages;
    wire channel, hann, wide, peak, clipped;
    wire [1:0] fft, zoom;
    assign {tick, number, epoch, requested, effective, dropped, mean_offset, peak_offset,
            averages, channel, fft, zoom, hann, wide, peak, clipped} = bus_event[300:0];

    capability_spectrum_packet_writer #(.SID(SID), .INITIAL_SEQUENCE(INITIAL_SEQUENCE)) writer (
        .clk(bus_clk), .reset(bus_reset),
        .report_valid(bus_valid && is_report), .report_ready(bus_report_ready),
        .tick_in(tick), .report_in(number), .epoch_in(epoch), .requested_in(requested),
        .effective_in(effective), .dropped_in(dropped), .mean_offset_in(mean_offset),
        .peak_offset_in(peak_offset), .averages_in(averages), .channel_in(channel),
        .fft_in(fft), .zoom_in(zoom), .hann_in(hann), .wide_in(wide), .peak_in(peak),
        .clipped_in(clipped), .code_valid(bus_valid && !is_report),
        .code_ready(bus_code_ready), .code_in(bus_event[15:0]), .*
    );
endmodule
