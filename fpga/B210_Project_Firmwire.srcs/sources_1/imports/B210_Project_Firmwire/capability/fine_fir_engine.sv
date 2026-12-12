// SPDX-License-Identifier: LGPL-3.0-or-later
// One shared fine FIR engine. Queue heads must remain stable until take.
// profiles belong to the queue heads. coefficient_profile selects an
// immutable bank for all tap reads in the accepted job.
// result_stale also covers retunes after the final tap. A consumer
// samples it with result_valid and result_ready.
module capability_fine_fir_engine #(
    parameter LANES = 24,
    parameter LANE_BITS = LANES > 1 ? $clog2(LANES) : 1,
    parameter PROFILE_BITS = 4
)(
    input wire clk, reset,
    input wire write_valid,
    input wire [LANE_BITS-1:0] write_lane,
    input wire [31:0] write_epoch, write_iq,
    output wire [31:0] write_sequence,
    input wire [LANES-1:0] pending,
    input wire [LANES-1:0][31:0] deadlines, anchors, epochs,
    input wire [LANES-1:0][31:0] sequences, drops, live_epochs,
    input wire [LANES-1:0][7:0] flags,
    input wire [LANES-1:0][63:0] ticks,
    input wire [LANES-1:0][PROFILE_BITS-1:0] profiles,
    output wire [LANES-1:0] take,
    output reg [PROFILE_BITS-1:0] coefficient_profile,
    output wire [4:0] coefficient_index,
    input wire signed [17:0] coefficient,
    output wire result_valid,
    input wire result_ready,
    output wire result_stale,
    output reg [LANE_BITS-1:0] result_lane,
    output reg [31:0] result_epoch, result_deadline,
    output reg [31:0] result_sequence, result_dropped,
    output reg [7:0] result_flags,
    output reg [63:0] result_tick,
    output wire signed [15:0] result_i, result_q
);
    wire job_valid;
    wire [LANE_BITS-1:0] job_lane;
    wire [31:0] job_deadline;
    reg busy, issuing, stale_history;
    assign result_stale = result_valid &&
        (stale_history || result_epoch != live_epochs[result_lane]);
    reg [31:0] anchor;
    reg [4:0] pair_index, returned_pair;
    reg signed [17:0] returned_coefficient;
    wire history_ready, history_valid, history_stale, mac_ready;
    wire [31:0] a, b;
    reg pair_valid;
    reg [4:0] mac_pair;
    reg signed [17:0] mac_coefficient;
    reg [31:0] mac_a, mac_b;
    wire pair_ready = !pair_valid || mac_ready;
    wire issue = issuing && history_ready;
    assign coefficient_index = pair_index;

    capability_fine_fir_dispatch #(.LANES(LANES), .LANE_BITS(LANE_BITS)) dispatcher (
        .job_ready(!busy), .*
    );
    capability_fine_fir_history #(.LANES(LANES), .LANE_BITS(LANE_BITS)) history (
        .read_valid(issuing), .read_ready(history_ready), .read_lane(result_lane),
        .read_epoch(result_epoch), .read_anchor(anchor), .read_pair(pair_index),
        .result_valid(history_valid), .result_ready(pair_ready), .result_stale(history_stale),
        .result_a(a), .result_b(b), .*
    );
    capability_fine_fir_mac mac (
        .valid(pair_valid), .ready(mac_ready),
        .first(mac_pair == 0), .last(mac_pair == 31),
        .a_i(mac_a[31:16]), .a_q(mac_a[15:0]), .b_i(mac_b[31:16]), .b_q(mac_b[15:0]),
        .coefficient(mac_coefficient), .*
    );

    always @(posedge clk) begin
        if (reset)
            pair_valid <= 0;
        else if (pair_ready) begin
            pair_valid <= history_valid;
            if (history_valid) begin
                mac_pair <= returned_pair;
                mac_coefficient <= returned_coefficient;
                mac_a <= a;
                mac_b <= b;
            end
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            busy <= 0;
            issuing <= 0;
            coefficient_profile <= 0;
            stale_history <= 0;
        end else if (job_valid && !busy) begin
            busy <= 1;
            issuing <= 1;
            stale_history <= 0;
            result_lane <= job_lane;
            result_epoch <= epochs[job_lane];
            coefficient_profile <= profiles[job_lane];
            result_deadline <= job_deadline;
            result_tick <= ticks[job_lane];
            result_sequence <= sequences[job_lane];
            result_dropped <= drops[job_lane];
            result_flags <= flags[job_lane];
            anchor <= anchors[job_lane];
            pair_index <= 0;
        end else begin
            if (issue) begin
                returned_pair <= pair_index;
                returned_coefficient <= coefficient;
                pair_index <= pair_index + 1'b1;
                if (pair_index == 31) issuing <= 0;
            end
            if (history_valid && pair_ready && history_stale)
                stale_history <= 1;
            if (result_valid && result_ready)
                busy <= 0;
        end
    end
endmodule
