// SPDX-License-Identifier: LGPL-3.0-or-later
// Continuous-phase complex mixer. The signed phase step is in turns
// modulo 2^32 per valid radio sample. Negate a positive tuning offset.
module capability_spectrum_zoom_mixer #(
    parameter ROM_FILE = "spectrum_zoom_nco.mem"
)(
    input wire clk, reset,
    input wire [31:0] phase_step,
    input wire sample_valid,
    input wire signed [11:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output reg output_valid,
    output reg signed [12:0] output_i, output_q,
    output reg [63:0] output_tick
);
    reg [35:0] oscillator [0:4095];
    initial $readmemh(ROM_FILE, oscillator);

    reg [31:0] phase;
    reg [35:0] coefficient;
    reg signed [11:0] i_sample, q_sample;
    reg [63:0] coefficient_tick, product_tick;
    reg coefficient_valid, product_valid;
    wire signed [17:0] cosine = coefficient[35:18];
    wire signed [17:0] sine = coefficient[17:0];
    reg signed [29:0] ic, qs, qc, is_product;
    wire signed [30:0] real_sum = $signed(ic) - $signed(qs);
    wire signed [30:0] imag_sum = $signed(qc) + $signed(is_product);
    // Round to nearest, with exact half ties away from zero.
    wire signed [30:0] rounded_i = real_sum + (real_sum[30] ? 31'sd32767 : 31'sd32768);
    wire signed [30:0] rounded_q = imag_sum + (imag_sum[30] ? 31'sd32767 : 31'sd32768);
    wire [31:0] nearest_phase = phase + 32'h00080000;

    always @(posedge clk) begin
        if (reset) begin
            phase <= 0;
            coefficient_valid <= 0;
            product_valid <= 0;
            output_valid <= 0;
        end else begin
            coefficient_valid <= sample_valid;
            product_valid <= coefficient_valid;
            output_valid <= product_valid;
            if (sample_valid) begin
                phase <= phase + phase_step;
                coefficient <= oscillator[nearest_phase[31:20]];
                i_sample <= sample_i;
                q_sample <= sample_q;
                coefficient_tick <= sample_tick;
            end
            if (coefficient_valid) begin
                ic <= i_sample * cosine;
                qs <= q_sample * sine;
                qc <= q_sample * cosine;
                is_product <= i_sample * sine;
                product_tick <= coefficient_tick;
            end
            if (product_valid) begin
                output_i <= rounded_i[28:16];
                output_q <= rounded_q[28:16];
                output_tick <= product_tick;
            end
        end
    end
endmodule
