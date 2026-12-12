// SPDX-License-Identifier: LGPL-3.0-or-later
// Arm the cutoff before any result at or after it is offered.
// Keep the cutoff armed until the lane is disabled or its epoch is reset.
module capability_lane_departure #(
    parameter LANES = 2,
    parameter LANE_BITS = LANES > 1 ? $clog2(LANES) : 1
)(
    input wire [LANES-1:0] armed,
    input wire [LANES-1:0][63:0] cutoff,
    input wire [LANES-1:0] lane_safe_valid,
    input wire [LANES-1:0][63:0] lane_safe_tick,
    output wire [LANES-1:0] drained,
    input wire result_valid, result_stale,
    input wire [LANE_BITS-1:0] result_lane,
    input wire [63:0] result_tick,
    output wire result_ready,
    output wire output_valid,
    input wire output_ready
);
    wire retire = result_stale || (armed[result_lane] &&
        $signed(result_tick - cutoff[result_lane]) >= 0);
    assign output_valid = result_valid && !retire;
    assign result_ready = (result_valid && retire) || output_ready;

    for (genvar lane = 0; lane < LANES; lane++) begin : bounds
        assign drained[lane] = armed[lane] && lane_safe_valid[lane] &&
            $signed(lane_safe_tick[lane] - cutoff[lane]) >= 0;
    end
endmodule
