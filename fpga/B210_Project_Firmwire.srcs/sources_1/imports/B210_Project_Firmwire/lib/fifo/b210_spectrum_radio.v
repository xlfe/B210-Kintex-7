// SPDX-License-Identifier: LGPL-3.0-or-later
// Passive radio-clock observer. Finishing a partial input frame on stop
// avoids shifting the frame alignment on the next acquisition.
module b210_spectrum_radio (
    input wire bus_clk, bus_reset, lease,
    input wire radio_clk, requested,
    input wire [11:0] sample_i, sample_q,
    input wire [63:0] tick,
    input wire [31:0] tag,
    output wire enabled,
    output wire [31:0] dropped,
    output wire fault,
    output wire report_valid,
    input wire report_ready,
    output wire [97:0] report_meta,
    output wire [31:0] report_sequence, report_dropped,
    output wire bin_valid,
    input wire bin_ready,
    output wire [37:0] bin_mean, bin_peak
);
    wire reset, lease_radio, report_fault, fft_fault;
    reg [9:0] position;
    wire sampling = !reset && (enabled || (|position));
    wire result_valid;
    wire [9:0] result_bin;
    wire [37:0] mean, peak;
    wire [97:0] meta;
    assign enabled = requested && lease_radio && !reset;
    assign fault = report_fault || fft_fault;

    xpm_cdc_async_rst #(.DEST_SYNC_FF(4)) reset_sync (
        .src_arst(bus_reset), .dest_clk(radio_clk), .dest_arst(reset)
    );
    xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(1)) lease_sync (
        .src_clk(bus_clk), .src_in(lease), .dest_clk(radio_clk), .dest_out(lease_radio)
    );

    always @(posedge radio_clk)
        if (reset)
            position <= 0;
        else if (sampling)
            position <= position + 1'b1;

    b210_spectrum_analyser analyser (
        .clk(radio_clk), .reset(reset), .in_valid(sampling),
        .in_i(sample_i), .in_q(sample_q), .in_tick(tick), .in_tag(tag),
        .out_valid(result_valid), .out_bin(result_bin), .out_mean(mean),
        .out_peak(peak), .out_meta(meta), .schedule_error(fft_fault)
    );
    b210_spectrum_report_fifo report_fifo (
        .reset(reset), .radio_clk(radio_clk), .enabled(enabled),
        .in_valid(result_valid), .in_bin(result_bin), .in_mean(mean),
        .in_peak(peak), .in_meta(meta), .dropped(dropped), .fault(report_fault),
        .bus_clk(bus_clk), .bus_reset(bus_reset), .report_valid(report_valid), .report_ready(report_ready),
        .report_meta(report_meta), .report_sequence(report_sequence), .report_dropped(report_dropped),
        .bin_valid(bin_valid), .bin_ready(bin_ready), .bin_mean(bin_mean), .bin_peak(bin_peak)
    );
endmodule
