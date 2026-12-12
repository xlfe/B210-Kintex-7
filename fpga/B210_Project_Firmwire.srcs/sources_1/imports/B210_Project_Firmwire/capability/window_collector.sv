// SPDX-License-Identifier: LGPL-3.0-or-later
// Single-clock staging for interleaved channeliser results. The producer
// supplies explicit window boundaries and can backpressure between windows.
module capability_window_collector #(
    parameter LANES = 24,
    parameter SAMPLES_PER_LANE = 2,
    parameter SLOTS = 2
)(
    input wire clk, reset,
    input wire begin_valid,
    output wire begin_ready,
    input wire [63:0] begin_tick,
    input wire [31:0] begin_cohort,
    input wire close_valid, abandon,
    output wire close_ready,
    input wire result_valid,
    output wire result_ready, result_error,
    input wire [4:0] result_lane,
    input wire [63:0] result_tick,
    input wire [31:0] result_sequence, result_epoch, result_dropped,
    input wire [7:0] result_flags,
    input wire [31:0] result_iq,
    output wire window_valid,
    input wire window_ready, window_done,
    output wire [63:0] window_tick,
    output wire [31:0] window_cohort,
    input wire [4:0] lane,
    input wire [7:0] sample_index,
    output wire [191:0] lane_descriptor,
    output wire [31:0] sample_word,
    output wire sample_valid
);
    localparam SLOT_BITS = SLOTS > 1 ? $clog2(SLOTS) : 1;
    localparam COUNT_BITS = $clog2(SAMPLES_PER_LANE + 1);
    wire [SLOT_BITS-1:0] write_slot, read_slot;
    wire reserved;
    reg claimed, bad_result;
    reg [63:0] active_tick;
    reg [31:0] active_cohort, discontinuous_lanes;

    reg [COUNT_BITS-1:0] counts [0:SLOTS*LANES-1];
    reg [63:0] first_ticks [0:SLOTS*LANES-1];
    reg [63:0] last_ticks [0:LANES-1];
    reg [12:0] strides [0:LANES-1];
    reg [31:0] sequences [0:SLOTS*LANES-1];
    reg [31:0] epochs [0:SLOTS*LANES-1];
    reg [31:0] drops [0:SLOTS*LANES-1];
    reg [7:0] flags [0:SLOTS*LANES-1];
    reg [31:0] samples [0:SLOTS*LANES*SAMPLES_PER_LANE-1];
    wire [31:0] destination = write_slot * LANES + result_lane;
    wire [31:0] source_lane = read_slot * LANES + lane;
    wire [COUNT_BITS-1:0] current_count = counts[destination];
    wire valid_result = result_lane < LANES && active_cohort[result_lane] &&
        result_tick >= active_tick && result_tick - active_tick < 4480 &&
        current_count < SAMPLES_PER_LANE &&
        (current_count == 0 || (result_tick > last_ticks[result_lane] &&
                                result_epoch == epochs[destination]));
    wire take_result = result_valid && result_ready;
    wire unstable_lane = discontinuous_lanes[result_lane];
    wire [63:0] tick_delta = result_tick - last_ticks[result_lane];
    wire discontinuity = current_count != 0 &&
        (result_sequence != sequences[destination] + 32'(current_count) ||
         result_dropped != drops[destination] ||
         (current_count > 1 && tick_delta != {51'd0, strides[result_lane]}));
    wire structural_error = take_result && !valid_result;
    wire reject_window = bad_result || structural_error;
    wire [15:0] stored_count = counts[source_lane];
    wire close = close_valid && close_ready;

    assign result_ready = reserved && !abandon;
    assign result_error = structural_error || (take_result && !unstable_lane && discontinuity);
    assign close_ready = reserved && !abandon;
    assign lane_descriptor = lane < LANES && stored_count != 0 ?
        {flags[source_lane], 3'b0, lane, stored_count, drops[source_lane],
         first_ticks[source_lane], epochs[source_lane], sequences[source_lane]} : 192'b0;
    assign sample_valid = claimed && lane < LANES && sample_index < stored_count;
    assign sample_word = sample_valid ?
        samples[source_lane * SAMPLES_PER_LANE + sample_index] : 32'b0;

    capability_sealed_window_queue #(.SLOTS(SLOTS), .META_BITS(96)) queue (
        .clk(clk), .reset(reset), .reserve_valid(begin_valid), .reserve_ready(begin_ready),
        .reserve_slot(write_slot), .seal_valid(close && !reject_window),
        .abandon(abandon || (close && reject_window)), .seal_ready(reserved),
        .seal_meta({active_tick, active_cohort}), .head_valid(window_valid),
        .head_ready(window_ready), .head_slot(read_slot),
        .head_meta({window_tick, window_cohort}), .head_release(window_done));

    always @(posedge clk) begin
        if (reset) begin
            claimed <= 0;
            bad_result <= 0;
        end else begin
            if (window_valid && window_ready)
                claimed <= 1;
            if (window_done)
                claimed <= 0;
            if (begin_valid && begin_ready) begin
                active_tick <= begin_tick;
                active_cohort <= begin_cohort;
                bad_result <= begin_cohort == 0;
                discontinuous_lanes <= 0;
                for (int index = 0; index < LANES; index++)
                    counts[write_slot * LANES + index] <= 0;
            end
            if (structural_error)
                bad_result <= 1;
            if (take_result && valid_result && !unstable_lane && discontinuity) begin
                // The descriptor cannot encode a gap inside a lane.
                // Drop this lane's whole record and retain the cohort.
                counts[destination] <= 0;
                discontinuous_lanes[result_lane] <= 1;
            end
            if (take_result && valid_result && !unstable_lane && !discontinuity) begin
                samples[destination * SAMPLES_PER_LANE + current_count] <= result_iq;
                counts[destination] <= current_count + 1'b1;
                last_ticks[result_lane] <= result_tick;
                if (current_count == 1)
                    strides[result_lane] <= tick_delta[12:0];
                if (current_count == 0) begin
                    first_ticks[destination] <= result_tick;
                    sequences[destination] <= result_sequence;
                    epochs[destination] <= result_epoch;
                    drops[destination] <= result_dropped;
                    flags[destination] <= result_flags;
                end
            end
        end
    end
endmodule
