// SPDX-License-Identifier: LGPL-3.0-or-later
module capability_spectrum_sample_to_bin #(
    parameter INPUT_WIDTH = 12,
    parameter HANN_FILE = "spectrum_hann_q16.mem",
    parameter TWIDDLE_FILE = "spectrum_twiddle_4096.mem"
)(
    input wire clk, reset,
    input wire start,
    output wire start_ready,
    input wire [1:0] fft_code,
    input wire hann,
    input wire input_valid,
    output wire input_ready,
    input wire signed [INPUT_WIDTH-1:0] input_i, input_q,
    output wire output_valid,
    input wire output_ready,
    output wire [37:0] output_iq,
    output wire [11:0] output_index,
    output wire output_last, clipped
);
    reg loading, window_clipped;
    wire sample_clipped, fft_clipped;
    assign clipped = window_clipped || fft_clipped;
    reg [1:0] size_code;
    reg use_hann;
    reg [11:0] sample_index;
    wire [11:0] last_index = (13'd512 << size_code) - 1'b1;
    wire window_ready, window_valid, fft_accept;
    wire signed [18:0] window_i, window_q;
    assign input_ready = loading && window_ready;

    always @(posedge clk) begin
        if (reset)
            loading <= 0;
        else if (start && start_ready) begin
            loading <= 1;
            size_code <= fft_code;
            use_hann <= hann;
            sample_index <= 0;
        end else if (input_valid && input_ready) begin
            sample_index <= sample_index + 1'b1;
            if (sample_index == last_index)
                loading <= 0;
        end
    end

    always @(posedge clk) begin
        if (reset || (start && start_ready))
            window_clipped <= 0;
        else if (window_valid && fft_accept && sample_clipped)
            window_clipped <= 1;
    end

    capability_spectrum_window #(.INPUT_WIDTH(INPUT_WIDTH), .HANN_FILE(HANN_FILE)) window (
        .clk(clk), .reset(reset), .input_valid(input_valid && loading),
        .input_ready(window_ready), .fft_code(size_code), .hann(use_hann),
        .input_index(sample_index), .input_i(input_i), .input_q(input_q),
        .output_valid(window_valid), .output_ready(fft_accept),
        .output_i(window_i), .output_q(window_q), .clipped(sample_clipped)
    );
    capability_spectrum_fft_core #(.TWIDDLE_FILE(TWIDDLE_FILE)) fft (
        .clk(clk), .reset(reset), .start(start), .start_ready(start_ready),
        .fft_code(fft_code), .input_valid(window_valid), .input_ready(fft_accept),
        .input_iq({window_i, window_q}), .output_valid(output_valid),
        .output_ready(output_ready), .output_iq(output_iq),
        .output_index(output_index), .output_last(output_last), .clipped(fft_clipped)
    );
endmodule
