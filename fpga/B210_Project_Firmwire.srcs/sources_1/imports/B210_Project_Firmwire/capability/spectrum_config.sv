// SPDX-License-Identifier: LGPL-3.0-or-later
// Radio clock domain. The acquisition engine supplies a boundary after
// the current frame and before starting acquisition for the next one.
module capability_spectrum_config (
    input wire clk, reset,
    input wire frame_boundary,
    input wire config_valid,
    output wire config_ready,
    input wire [1:0] config_fft, config_zoom,
    input wire [15:0] config_averages,
    input wire [31:0] config_period_ticks,
    input wire config_hann, config_wide_codes, config_peak,
    input wire signed [25:0] config_mean_offset_q16, config_peak_offset_q16,
    input wire peak_reset_request,
    output reg config_error,
    output reg [1:0] active_fft, active_zoom,
    output reg [15:0] active_averages,
    output reg [31:0] active_period_ticks, epoch,
    output reg active_hann, active_wide_codes, active_peak,
    output reg signed [25:0] active_mean_offset_q16, active_peak_offset_q16,
    output wire config_apply, peak_clear
);
    // FFT codes represent 512 through 4096 points. Zoom codes represent
    // /1 through /8. The acquisition duration fits in 31 bits.
    wire [3:0] acquisition_shift = 4'd9 + {2'b0, config_fft} + {2'b0, config_zoom};
    wire [31:0] acquisition_ticks = {16'b0, config_averages} << acquisition_shift;
    wire config_fits = config_averages != 0 && acquisition_ticks <= config_period_ticks;
    wire [106:0] request = {config_fft, config_zoom, config_averages,
                           config_period_ticks, config_hann, config_wide_codes, config_peak,
                           config_mean_offset_q16, config_peak_offset_q16};
    reg [106:0] pending_config;
    reg pending, peak_pending;

    assign config_ready = !reset && !pending;
    assign config_apply = !reset && frame_boundary && pending;
    assign peak_clear = !reset && frame_boundary &&
        (pending || peak_pending || peak_reset_request);

    always @(posedge clk) begin
        if (reset) begin
            pending <= 0;
            peak_pending <= 0;
            config_error <= 0;
            epoch <= 0;
            active_fft <= 3;
            active_zoom <= 0;
            active_averages <= 16;
            active_period_ticks <= 2240000; // 25 frames/s at 56 MHz.
            active_hann <= 1;
            active_wide_codes <= 1;
            active_peak <= 0;
            // At full ADC scale the Hann window gives a 2^16 FFT
            // amplitude in the existing signed 19-bit code. Default
            // mean sums sixteen transforms before conversion to dB.
            active_mean_offset_q16 <= 26'sd7102189;
            active_peak_offset_q16 <= 26'sd6313057;
        end else begin
            config_error <= config_valid && config_ready && !config_fits;
            if (config_valid && config_ready && config_fits) begin
                pending_config <= request;
                pending <= 1;
            end
            if (config_apply) begin
                {active_fft, active_zoom, active_averages, active_period_ticks,
                 active_hann, active_wide_codes, active_peak,
                 active_mean_offset_q16, active_peak_offset_q16} <= pending_config;
                pending <= 0;
                epoch <= epoch + 1'b1;
            end
            if (peak_reset_request)
                peak_pending <= 1;
            if (peak_clear)
                peak_pending <= 0;
        end
    end
endmodule
