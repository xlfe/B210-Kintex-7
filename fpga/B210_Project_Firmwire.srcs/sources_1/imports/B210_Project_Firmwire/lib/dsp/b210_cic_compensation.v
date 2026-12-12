// SPDX-License-Identifier: LGPL-3.0-or-later
// Stereo compensation at the final decimation rate, before the scaler.
module b210_cic_compensation #(
    parameter ROM_FILE = "cic_compensation.mem"
) (
    input wire clk, reset, run, requested_enable,
    input wire [7:0] cic_rate,
    input wire [1:0] halfband_code,
    input wire in_valid,
    input wire [23:0] in_i, in_q,
    output wire active, out_valid,
    output wire [23:0] out_i, out_q
);
    wire [107:0] coefficients;
    wire fir_valid;
    wire [23:0] fir_i, fir_q;
    wire fir_reset = reset || !run || !active;

    b210_cic_compensation_bank #(.ROM_FILE(ROM_FILE)) bank (
        .clk(clk), .reset(reset), .run(run), .requested_enable(requested_enable),
        .cic_rate(cic_rate), .halfband_code(halfband_code),
        .active(active), .coefficients(coefficients)
    );
    b210_cic_compensation_fir filter_i (
        .clk(clk), .reset(fir_reset), .in_valid(in_valid), .in_sample(in_i),
        .coefficients(coefficients), .out_valid(fir_valid), .out_sample(fir_i)
    );
    b210_cic_compensation_fir filter_q (
        .clk(clk), .reset(fir_reset), .in_valid(in_valid), .in_sample(in_q),
        .coefficients(coefficients), .out_valid(), .out_sample(fir_q)
    );

    assign out_valid = active ? (run && fir_valid) : in_valid;
    assign out_i = active ? fir_i : in_i;
    assign out_q = active ? fir_q : in_q;
endmodule
