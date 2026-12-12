// SPDX-License-Identifier: LGPL-3.0-or-later
// Periodic Hann or unity applied to signed ADC-scale samples. Outputs
// use the signed 19-bit C2a FFT input scale.
module capability_spectrum_window #(
    parameter INPUT_WIDTH = 12,
    parameter HANN_FILE = "spectrum_hann_q16.mem"
)(
    input wire clk, reset,
    input wire input_valid,
    output wire input_ready,
    input wire [1:0] fft_code,
    input wire hann,
    input wire [11:0] input_index,
    input wire signed [INPUT_WIDTH-1:0] input_i, input_q,
    output reg output_valid,
    input wire output_ready,
    output reg signed [18:0] output_i, output_q,
    output reg clipped
);
    localparam PRODUCT_WIDTH = INPUT_WIDTH + 18;
    reg [16:0] coefficients [0:2047];
    initial $readmemh(HANN_FILE, coefficients);
    wire [11:0] full_index = input_index << (2'd3 - fft_code);
    wire [11:0] reflected = full_index[11] ? -full_index : full_index;
    reg [16:0] coefficient;
    reg unity, sample_valid;
    reg signed [INPUT_WIDTH-1:0] sample_i, sample_q;
    wire signed [17:0] weight = unity ? 18'sd65536 : $signed({1'b0, coefficient});
    wire signed [PRODUCT_WIDTH-1:0] product_i = sample_i * weight;
    wire signed [PRODUCT_WIDTH-1:0] product_q = sample_q * weight;
    wire output_advance = !output_valid || output_ready;
    assign input_ready = !reset && (!sample_valid || output_advance);

    function automatic [19:0] round_window(input signed [PRODUCT_WIDTH-1:0] product);
        reg signed [PRODUCT_WIDTH-1:0] floor_value, rounded;
        begin
            floor_value = product >>> 10;
            rounded = floor_value + $signed({1'b0, product[9] &&
                ((|product[8:0]) || floor_value[0])});
            if (rounded > 262143)
                round_window = {1'b1, 19'sd262143};
            else if (rounded < -262144)
                round_window = {1'b1, 19'h40000};
            else
                round_window = {1'b0, rounded[18:0]};
        end
    endfunction

    wire [19:0] rounded_i = round_window(product_i);
    wire [19:0] rounded_q = round_window(product_q);

    always @(posedge clk) begin
        if (reset) begin
            sample_valid <= 0;
            output_valid <= 0;
        end else begin
            if (output_advance) begin
                output_valid <= sample_valid;
                if (sample_valid) begin
                    output_i <= rounded_i[18:0];
                    output_q <= rounded_q[18:0];
                    clipped <= rounded_i[19] || rounded_q[19];
                end
            end
            if (input_ready) begin
                sample_valid <= input_valid;
                if (input_valid) begin
                    coefficient <= coefficients[reflected[10:0]];
                    unity <= !hann || reflected == 2048;
                    sample_i <= input_i;
                    sample_q <= input_q;
                end
            end
        end
    end
endmodule
