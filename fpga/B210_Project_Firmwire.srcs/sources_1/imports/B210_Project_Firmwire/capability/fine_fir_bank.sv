// SPDX-License-Identifier: LGPL-3.0-or-later
// A single FIR engine and its lane queues. Submit at most one coarse
// sample per clock. A caller serialises simultaneous lane outputs.
module capability_fine_fir_bank #(
    parameter LANES = 24,
    parameter LANE_BITS = LANES > 1 ? $clog2(LANES) : 1,
    parameter ROM_FILE = "fine_fir_profiles.mem"
)(
    input wire clk, reset,
    input wire [LANES-1:0] configure, lane_enabled,
    input wire [LANES-1:0][31:0] live_epochs,
    input wire [LANES-1:0][15:0] coarse_decimations,
    input wire [LANES-1:0][3:0] lane_profiles,
    input wire sample_valid,
    input wire [LANE_BITS-1:0] sample_lane,
    input wire [31:0] sample_iq,
    input wire [63:0] sample_tick, window_end_tick,
    output wire result_valid,
    input wire result_ready,
    output wire result_stale,
    output wire [LANE_BITS-1:0] result_lane,
    output wire [31:0] result_epoch, result_deadline, result_sequence, result_dropped,
    output wire [7:0] result_flags,
    output wire [63:0] result_tick,
    output wire signed [15:0] result_i, result_q,
    output wire [LANES-1:0][31:0] dropped_total,
    output wire safe_valid,
    output reg [63:0] safe_tick,
    output wire [LANES-1:0] lane_safe_valid,
    output wire [LANES-1:0][63:0] lane_safe_tick,
    output wire [LANES-1:0] lanes_cover_window
);
    reg [31:0] cycle;
    always @(posedge clk)
        if (reset) cycle <= 0;
        else cycle <= cycle + 1'b1;

    wire [LANES-1:0] pending, take;
    wire [LANES-1:0][31:0] deadlines, anchors, epochs, sequences, drops;
    wire [LANES-1:0][63:0] ticks, frontiers;
    wire [LANES-1:0] frontier_valid;
    reg inflight;
    reg [63:0] inflight_tick;
    reg [LANE_BITS-1:0] inflight_lane;
    reg found_frontier;
    assign safe_valid = !reset && !(|configure) && (|lane_enabled) &&
        (&(frontier_valid | ~lane_enabled));

    function automatic earlier(input [63:0] candidate, bound);
        return $signed(candidate - bound) < 0;
    endfunction

    // Per lane, the next possible aperture is bounded by the producer
    // frontier, its pending queue head and any job already in the engine.
    // An accepted result stops constraining the watermark on the next clock.
    always @* begin
        safe_tick = 0;
        found_frontier = 0;
        for (int lane = 0; lane < LANES; lane++) if (lane_enabled[lane]) begin
            if (!found_frontier || earlier(frontiers[lane], safe_tick)) safe_tick = frontiers[lane];
            if (pending[lane] && earlier(ticks[lane], safe_tick)) safe_tick = ticks[lane];
            found_frontier = 1;
        end
        if (inflight && lane_enabled[inflight_lane] && earlier(inflight_tick, safe_tick))
            safe_tick = inflight_tick;
    end

    always @(posedge clk) begin
        if (reset) inflight <= 0;
        else begin
            if (result_valid && result_ready) inflight <= 0;
            for (int lane = 0; lane < LANES; lane++)
                if (take[lane]) begin
                    inflight <= 1;
                    inflight_tick <= ticks[lane];
                    inflight_lane <= LANE_BITS'(lane);
                end
        end
    end
    wire [LANES-1:0][3:0] profiles;
    wire [31:0] write_sequence;
    wire [3:0] coefficient_profile;
    wire [4:0] coefficient_index;
    wire signed [17:0] coefficient;
    wire profile_valid, engine_stale;
    wire write_valid = sample_valid && sample_lane < LANES && lane_enabled[sample_lane] && !configure[sample_lane];

    for (genvar lane = 0; lane < LANES; lane++) begin : producers
        localparam INDEX = lane;
        wire feed = write_valid && sample_lane == INDEX;
        wire [63:0] queued_bound = pending[INDEX] && earlier(ticks[INDEX], frontiers[INDEX])
            ? ticks[INDEX] : frontiers[INDEX];
        assign lane_safe_valid[INDEX] = !reset && !configure[INDEX] &&
            lane_enabled[INDEX] && frontier_valid[INDEX];
        assign lane_safe_tick[INDEX] = inflight && inflight_lane == INDEX &&
            earlier(inflight_tick, queued_bound) ? inflight_tick : queued_bound;
        // The window consumer needs a bound check, not the minimum
        // timestamp itself. Test the three sources in parallel.
        assign lanes_cover_window[INDEX] = !lane_enabled[INDEX] ||
            (lane_safe_valid[INDEX] && !earlier(frontiers[INDEX], window_end_tick) &&
             (!pending[INDEX] || !earlier(ticks[INDEX], window_end_tick)) &&
             (!inflight || inflight_lane != INDEX || !earlier(inflight_tick, window_end_tick)));


        capability_fine_fir_lane_queue producer (
            .clk(clk), .reset(reset), .configure(configure[INDEX]),
            .coarse_decimation(coarse_decimations[INDEX]), .profile(lane_profiles[INDEX]),
            .epoch(live_epochs[INDEX]), .cycle(cycle),
            .sample_valid(feed), .sample_tick(sample_tick),
            .history_sequence(write_sequence), .take(take[INDEX]), .pending(pending[INDEX]),
            .deadline(deadlines[INDEX]), .anchor(anchors[INDEX]), .job_epoch(epochs[INDEX]),
            .job_profile(profiles[INDEX]), .tick(ticks[INDEX]), .sequence_number(sequences[INDEX]),
            .drops(drops[INDEX]), .dropped_total(dropped_total[INDEX]),
            .frontier_valid(frontier_valid[INDEX]), .frontier_tick(frontiers[INDEX])
        );
    end

    capability_fine_fir_profiles #(.ROM_FILE(ROM_FILE)) rom (
        .profile(coefficient_profile), .pair_index(coefficient_index), .*
    );
    assign result_stale = engine_stale || (result_valid && (!profile_valid || !lane_enabled[result_lane]));

    capability_fine_fir_engine #(.LANES(LANES), .LANE_BITS(LANE_BITS)) engine (
        .write_valid(write_valid), .write_lane(sample_lane), .write_iq(sample_iq),
        .write_epoch(live_epochs[sample_lane]), .flags({(8*LANES){1'b0}}),
        .result_stale(engine_stale), .*
    );
endmodule
