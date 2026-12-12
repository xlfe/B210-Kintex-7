// SPDX-License-Identifier: LGPL-3.0-or-later
// Passive radio tap. Each transform acquires a fresh block at the
// selected input rate. Samples between acquisitions are ignored.
module capability_spectrum_radio_core #(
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
    // Accept metadata before accepting the first code of each report.
    output wire report_valid,
    input wire report_ready,
    output reg [31:0] report_number, effective_period_ticks,
    output wire signed [25:0] active_mean_offset_q16, active_peak_offset_q16,
    output wire output_valid,
    input wire output_ready,
    output wire [11:0] output_bin,
    output wire output_peak, output_last,
    output wire signed [15:0] output_code,
    output reg [63:0] frame_tick,
    output reg frame_clipped
);
    enum reg [1:0] {WAIT_DUE, START_FFT, RUN_FFT, DRAIN_REPORT} state;
    reg [31:0] remaining;
    reg [15:0] block_index;
    reg first_sample;
    wire frame_boundary = !reset && enable && state == WAIT_DUE && remaining == 0;
    wire peak_clear;
    reg have_previous_tick;
    wire [63:0] tick_delta = sample_tick - frame_tick;
    wire encoder_valid;
    reg metadata_sent;
    // Codes can become ready while the final FFT is still draining.
    // Its transform-wide clipping result is final before its first bin.
    assign report_valid = !reset && encoder_valid && !metadata_sent;
    assign output_valid = !reset && encoder_valid && metadata_sent;
    capability_spectrum_config config_i (.config_apply(), .*);
    wire fft_start_ready, fft_sample_ready, fft_valid, fft_ready, fft_last, fft_clipped;
    wire [37:0] fft_iq;
    wire [11:0] fft_bin;

    capability_spectrum_sample_to_bin #(.INPUT_WIDTH(INPUT_WIDTH), .HANN_FILE(HANN_FILE),
                                        .TWIDDLE_FILE(TWIDDLE_FILE)) transform (
        .clk(clk), .reset(reset), .start(state == START_FFT), .start_ready(fft_start_ready),
        .fft_code(active_fft), .hann(active_hann), .input_valid(sample_valid),
        .input_ready(fft_sample_ready), .input_i(sample_i), .input_q(sample_q),
        .output_valid(fft_valid), .output_ready(fft_ready), .output_iq(fft_iq),
        .output_index(fft_bin), .output_last(fft_last), .clipped(fft_clipped)
    );

    capability_spectrum_power_to_db #(.LOG_FILE(LOG_FILE)) report (
        .clk(clk), .reset(reset), .fft_code(active_fft), .averages(active_averages),
        .peak_enable(active_peak), .clear_peak(peak_clear), .wide_codes(active_wide_codes),
        .mean_offset_q16(active_mean_offset_q16), .peak_offset_q16(active_peak_offset_q16),
        .input_valid(fft_valid), .input_ready(fft_ready), .input_bin(fft_bin),
        .input_i(fft_iq[37:19]), .input_q(fft_iq[18:0]),
        .output_valid(encoder_valid), .output_ready(metadata_sent && output_ready), .*
    );

    always @(posedge clk) begin
        if (reset) begin
            state <= WAIT_DUE;
            remaining <= 0;
            frame_tick <= 0;
            report_number <= 0;
            effective_period_ticks <= 0;
            have_previous_tick <= 0;
            metadata_sent <= 0;
            frame_clipped <= 0;
            block_index <= 0;
            first_sample <= 0;
        end else begin
            if (report_valid && report_ready)
                metadata_sent <= 1;
            if (remaining != 0)
                remaining <= remaining - 1'b1;
            if (first_sample && fft_sample_ready && sample_valid) begin
                frame_tick <= sample_tick;
                effective_period_ticks <= !have_previous_tick ? 32'd0 :
                    (|tick_delta[63:32]) ? 32'hffffffff : tick_delta[31:0];
                have_previous_tick <= 1;
                remaining <= active_period_ticks - 1'b1;
                first_sample <= 0;
            end
            if (fft_valid && fft_ready && fft_clipped)
                frame_clipped <= 1;
            case (state)
                WAIT_DUE: if (frame_boundary) begin
                    block_index <= 0;
                    first_sample <= 1;
                    frame_clipped <= 0;
                    state <= START_FFT;
                end
                START_FFT: if (fft_start_ready) state <= RUN_FFT;
                RUN_FFT: if (fft_valid && fft_ready && fft_last) begin
                    if (block_index == active_averages - 1'b1) begin
                        state <= DRAIN_REPORT;
                    end else begin
                        block_index <= block_index + 1'b1;
                        state <= START_FFT;
                    end
                end
                DRAIN_REPORT: if (output_valid && output_ready && output_last) begin
                    metadata_sent <= 0;
                    report_number <= report_number + 1'b1;
                    state <= WAIT_DUE;
                end
                default: state <= WAIT_DUE;
            endcase
        end
    end
endmodule
