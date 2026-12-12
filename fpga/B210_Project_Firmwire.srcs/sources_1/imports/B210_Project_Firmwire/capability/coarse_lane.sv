// SPDX-License-Identifier: LGPL-3.0-or-later
// One post-mixer lane at 224 MHz with at most one 56 MHz input sample
// every four clocks. The output is twice the selected final lane rate.
module capability_coarse_lane #(
    parameter COEFF_FILE = "spectrum_zoom_halfband.mem"
)(
    input wire clk, reset,
    input wire [2:0] rate_index,
    input wire sample_valid,
    input wire signed [15:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire output_valid,
    output wire signed [15:0] output_i, output_q,
    output wire [63:0] output_tick,
    output wire overrun
);
    localparam WIDTH = 20, STAGES = 5;
    reg [2:0] active_rate;
    wire lane_reset = reset || active_rate != rate_index;
    always @(posedge clk) active_rate <= rate_index;

    // Indices follow total decimations 28, 56, 112, 224,
    // 280, 560, 1120 and 2240.
    wire [2:0] stage_count = {1'b0, active_rate[1:0]} + (active_rate[2] ? 3'd2 : 3'd1);
    wire cic_valid;
    wire signed [15:0] cic_i, cic_q;
    wire [STAGES:0] valid;
    wire [STAGES-1:0] halfband_overrun;
    wire signed [WIDTH-1:0] i_word [0:STAGES], q_word [0:STAGES];
    wire [63:0] tick [0:STAGES];

    capability_coarse_cic #(.RATE(0)) cic (
        .clk(clk), .reset(lane_reset), .rate_35(rate_index[2]),
        .sample_valid(sample_valid), .sample_i(sample_i), .sample_q(sample_q),
        .sample_tick(sample_tick), .output_valid(cic_valid), .output_i(cic_i),
        .output_q(cic_q), .output_tick(tick[0])
    );
    assign valid[0] = cic_valid;
    assign i_word[0] = cic_i;
    assign q_word[0] = cic_q;

    for (genvar stage = 0; stage < STAGES; stage++) begin : stages
        localparam IN_STAGE = stage;
        localparam OUT_STAGE = stage + 1;
        wire feed = valid[IN_STAGE] && IN_STAGE < stage_count;
        capability_spectrum_zoom_halfband #(
            .LANES(1), .WIDTH(WIDTH), .SHIFT_TICKS(1), .PIPELINED_OUTPUT(1),
            .HISTORY_STYLE("distributed"), .COEFF_FILE(COEFF_FILE)
        ) halfband (
            .clk(clk), .reset(lane_reset), .sample_valid(feed),
            .sample_i(i_word[IN_STAGE]), .sample_q(q_word[IN_STAGE]), .sample_tick(tick[IN_STAGE]),
            .output_valid(valid[OUT_STAGE]), .output_i(i_word[OUT_STAGE]), .output_q(q_word[OUT_STAGE]),
            .output_tick(tick[OUT_STAGE]), .overrun(halfband_overrun[IN_STAGE])
        );
    end

    function automatic signed [15:0] saturate(input signed [WIDTH-1:0] value);
        if (value > 32767) saturate = 16'sh7fff;
        else if (value < -32768) saturate = 16'sh8000;
        else saturate = value[15:0];
    endfunction

    assign output_valid = !lane_reset && valid[stage_count];
    assign output_i = saturate(i_word[stage_count]);
    assign output_q = saturate(q_word[stage_count]);
    assign output_tick = tick[stage_count];
    assign overrun = |halfband_overrun;
endmodule
