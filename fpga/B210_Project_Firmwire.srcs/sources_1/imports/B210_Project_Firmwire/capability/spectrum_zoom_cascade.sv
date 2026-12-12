// SPDX-License-Identifier: LGPL-3.0-or-later
// Input accepts a sample every four fast-clock cycles. Output port 0
// carries D2, port 1 D4 and port 2 D8. Ticks use the original radio clock.
module capability_spectrum_zoom_cascade #(
    parameter COEFF_FILE = "spectrum_zoom_halfband.mem"
)(
    input wire clk, reset,
    input wire sample_valid,
    input wire signed [15:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire [2:0] output_valid, overrun,
    output wire [2:0][15:0] output_i, output_q,
    output wire [2:0][63:0] output_tick
);
    wire [3:0] valid = {output_valid, sample_valid};
    wire [3:0][15:0] i_word = {output_i, sample_i};
    wire [3:0][15:0] q_word = {output_q, sample_q};
    wire [3:0][63:0] tick = {output_tick, sample_tick};

    for (genvar stage = 0; stage < 3; stage++) begin : bands
        // Keep history reads local and round the registered sum. The
        // full route missed setup through both history and rounding.
        capability_spectrum_zoom_halfband #(
            .LANES(stage == 0 ? 2 : 1),
            .HISTORY_STYLE("distributed"),
            .PIPELINED_OUTPUT(1),
            .COEFF_FILE(COEFF_FILE)
        ) stage_i (
            .clk(clk), .reset(reset), .sample_valid(valid[stage]),
            .sample_tick(tick[stage]), .sample_i(i_word[stage]), .sample_q(q_word[stage]),
            .output_valid(output_valid[stage]), .output_tick(output_tick[stage]),
            .output_i(output_i[stage]), .output_q(output_q[stage]), .overrun(overrun[stage])
        );
    end
endmodule
