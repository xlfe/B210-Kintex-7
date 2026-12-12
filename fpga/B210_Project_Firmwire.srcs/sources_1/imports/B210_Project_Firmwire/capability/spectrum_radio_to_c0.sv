// SPDX-License-Identifier: LGPL-3.0-or-later
// The radio and bus resets must flush the same stream.
module capability_spectrum_radio_to_c0 #(
    parameter [31:0] SID = 32'hc0,
    parameter CHANNEL = 1'b0,
    parameter INPUT_WIDTH = 12,
    parameter HANN_FILE = "spectrum_hann_q16.mem",
    parameter TWIDDLE_FILE = "spectrum_twiddle_4096.mem",
    parameter LOG_FILE = "spectrum_log_q16.mem"
)(
    input wire clk, reset, enable,
    input wire config_valid,
    output wire config_ready, config_error,
    input wire [1:0] config_fft, config_zoom,
    input wire [15:0] config_averages,
    input wire [31:0] config_period_ticks,
    input wire config_hann, config_wide_codes, config_peak,
    input wire signed [25:0] config_mean_offset_q16, config_peak_offset_q16,
    input wire peak_reset_request,
    output wire [1:0] active_zoom, active_fft,
    output wire active_hann, active_wide_codes, active_peak,
    output wire [15:0] active_averages,
    output wire [31:0] active_period_ticks, epoch,
    // Upstream supplies samples at active_zoom and the original radio tick.
    input wire sample_valid,
    input wire signed [INPUT_WIDTH-1:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    input wire bus_clk, bus_reset,
    output wire [63:0] c0_tdata,
    output wire c0_tlast, c0_tvalid, report_done,
    input wire c0_tready
);
    wire report_valid, report_ready, output_valid, output_ready, frame_clipped;
    wire [31:0] report_number, effective_period_ticks;
    wire signed [25:0] active_mean_offset_q16, active_peak_offset_q16;
    wire signed [15:0] output_code;
    wire [63:0] frame_tick;

    capability_spectrum_radio_core #(
        .INPUT_WIDTH(INPUT_WIDTH), .HANN_FILE(HANN_FILE), .TWIDDLE_FILE(TWIDDLE_FILE), .LOG_FILE(LOG_FILE)
    ) radio (.output_bin(), .output_peak(), .output_last(), .*);

    capability_spectrum_report_to_c0 #(.SID(SID)) transport (
        .radio_clk(clk), .radio_reset(reset),
        .tick_in(frame_tick), .report_in(report_number), .epoch_in(epoch),
        .requested_in(active_period_ticks), .effective_in(effective_period_ticks),
        .dropped_in(32'd0), .mean_offset_in(active_mean_offset_q16),
        .peak_offset_in(active_peak_offset_q16), .averages_in(active_averages),
        .channel_in(CHANNEL), .fft_in(active_fft), .zoom_in(active_zoom),
        .hann_in(active_hann), .wide_in(active_wide_codes), .peak_in(active_peak),
        .clipped_in(frame_clipped), .code_valid(output_valid),
        .code_ready(output_ready), .code_in(output_code), .*
    );
endmodule
