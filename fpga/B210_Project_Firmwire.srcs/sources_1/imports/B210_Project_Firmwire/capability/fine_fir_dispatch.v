// SPDX-License-Identifier: LGPL-3.0-or-later
// Producers hold each queue head until its corresponding ready bit is set.
module capability_fine_fir_dispatch #(
    parameter LANES = 8,
    parameter LANE_BITS = LANES > 1 ? $clog2(LANES) : 1
)(
    input wire clk, reset,
    input wire [LANES-1:0] pending,
    input wire [32*LANES-1:0] deadlines,
    output wire [LANES-1:0] take,
    output wire job_valid,
    output wire [LANE_BITS-1:0] job_lane,
    output wire [31:0] job_deadline,
    input wire job_ready
);
    localparam LEVELS = $clog2(LANES);
    localparam LEAVES = 1 << LEVELS;
    reg [LEVELS:0] active;
    wire sample_heads = !reset && !(|active);
    wire valid [1:2*LEAVES-1];
    wire [31:0] deadline [1:2*LEAVES-1];
    wire [LANE_BITS-1:0] lane [1:2*LEAVES-1];
    wire accept = job_valid && job_ready;
    assign job_valid = !reset && active[LEVELS] && valid[1];
    assign job_lane = lane[1];
    assign job_deadline = deadline[1];
    assign take = accept ? ({{(LANES-1){1'b0}}, 1'b1} << job_lane) : {LANES{1'b0}};

    // Only one snapshot travels through the tree. A reserved producer
    // head is consumed on acceptance, before the next snapshot.
    always @(posedge clk) begin
        if (reset || (active[LEVELS] && (!valid[1] || accept)))
            active <= 0;
        else if (!active[LEVELS])
            active <= (active << 1) | {{LEVELS{1'b0}}, sample_heads && (|pending)};
    end

    genvar node, level, slot;
    generate
        for (node = 0; node < LEAVES; node = node + 1) begin : leaves
            reg head_valid;
            reg [31:0] head_deadline;
            if (node < LANES) begin : present
                always @(posedge clk) if (sample_heads) begin
                    head_valid <= pending[node];
                    head_deadline <= deadlines[32*node+:32];
                end
                assign valid[LEAVES+node] = head_valid;
                assign deadline[LEAVES+node] = head_deadline;
            end else begin : padding
                assign valid[LEAVES+node] = 0;
                assign deadline[LEAVES+node] = 0;
            end
            assign lane[LEAVES+node] = node[LANE_BITS-1:0];
        end
        for (level = 1; level <= LEVELS; level = level + 1) begin : stages
            for (slot = 0; slot < (LEAVES >> level); slot = slot + 1) begin : comparison
                localparam INDEX = (LEAVES >> level) + slot;
                localparam LEFT = INDEX * 2, RIGHT = LEFT + 1;
                reg selected_valid;
                reg [31:0] selected_deadline;
                reg [LANE_BITS-1:0] selected_lane;
                // Wrap-aware order requires live deadlines within a half
                // range of this timebase. Ties preserve ascending lane.
                wire select_right = valid[RIGHT] && (!valid[LEFT]
                    || $signed(deadline[RIGHT] - deadline[LEFT]) < 0);
                always @(posedge clk) if (active[level-1]) begin
                    selected_valid <= valid[LEFT] || valid[RIGHT];
                    selected_deadline <= select_right ? deadline[RIGHT] : deadline[LEFT];
                    selected_lane <= select_right ? lane[RIGHT] : lane[LEFT];
                end
                assign valid[INDEX] = selected_valid;
                assign deadline[INDEX] = selected_deadline;
                assign lane[INDEX] = selected_lane;
            end
        end
    endgenerate
endmodule
