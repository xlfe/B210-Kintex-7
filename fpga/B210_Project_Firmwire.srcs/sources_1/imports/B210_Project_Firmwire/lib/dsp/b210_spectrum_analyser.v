// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_spectrum_analyser #(
    parameter LOG_N = 10,
    parameter AVERAGE_LOG2 = 9,
    parameter WINDOW_FILE = "spectrum_window.mem",
    parameter TWIDDLE_FILE = "spectrum_twiddle.mem"
) (
    input wire clk, reset, in_valid,
    input wire signed [11:0] in_i, in_q,
    input wire [63:0] in_tick,
    input wire [31:0] in_tag,
    output wire out_valid,
    output wire [LOG_N-1:0] out_bin,
    output wire [37:0] out_mean, out_peak,
    output wire [97:0] out_meta,
    output wire schedule_error
);
    wire fft_valid;
    wire [LOG_N-1:0] fft_bin;
    wire [37:0] fft_power;
    wire [97:0] fft_meta;

    b210_spectrum_fft #(.LOG_N(LOG_N), .WINDOW_FILE(WINDOW_FILE), .TWIDDLE_FILE(TWIDDLE_FILE)) fft (
        .clk(clk), .reset(reset), .in_valid(in_valid), .in_i(in_i), .in_q(in_q),
        .in_tick(in_tick), .in_tag(in_tag), .out_valid(fft_valid), .out_bin(fft_bin),
        .out_power(fft_power), .out_meta(fft_meta), .schedule_error(schedule_error)
    );
    b210_spectrum_average #(.LOG_N(LOG_N), .AVERAGE_LOG2(AVERAGE_LOG2)) average (
        .clk(clk), .reset(reset), .in_valid(fft_valid), .in_bin(fft_bin),
        .in_power(fft_power), .in_meta(fft_meta), .out_valid(out_valid), .out_bin(out_bin),
        .out_mean(out_mean), .out_peak(out_peak), .out_meta(out_meta)
    );
endmodule
