// SPDX-License-Identifier: LGPL-3.0-or-later
// Serialize a completed window from a lane-indexed source. The source
// keeps its descriptors and samples stable until window_done.
module capability_window_ingress #(
    parameter LANES = 24,
    parameter IQ_WORDS = 48
)(
    input wire clk, reset,
    input wire window_valid,
    output wire window_ready,
    input wire [63:0] window_tick,
    input wire [31:0] window_cohort,
    output wire window_done, window_error,
    output reg [4:0] lane,
    input wire [191:0] lane_descriptor,
    output reg [7:0] sample_index,
    input wire [31:0] sample_word,
    input wire sample_valid,
    output wire sample_take,
    output wire reserve_valid,
    input wire reserve_ready,
    output wire metadata_valid,
    input wire metadata_ready,
    output reg [63:0] metadata_word,
    output wire iq_input_valid,
    input wire iq_input_ready,
    output wire [31:0] iq_input_word,
    output wire seal_valid, abandon,
    input wire seal_ready
);
    enum reg [3:0] {IDLE, TICK, COHORT, LANE, LOW, HIGH, IQ, SEAL, REJECT} state;
    reg [63:0] tick;
    reg [31:0] cohort;
    reg [127:0] record;
    reg [13:0] total;
    reg [7:0] lane_count;
    wire [127:0] packed_record;
    wire fits;
    wire [15:0] proposed_count = lane_descriptor[175:160];
    wire [16:0] proposed_total = {3'b0, total} + {1'b0, proposed_count};
    wire lane_ok = fits && (proposed_count == 0 ||
        (cohort[lane] && lane_descriptor[183:176] == {3'b0, lane}
         && proposed_total <= IQ_WORDS));

    capability_pack_lane_metadata pack (
        .window_tick(tick), .descriptor(lane_descriptor),
        .record(packed_record), .fits(fits));

    assign reserve_valid = !reset && state == IDLE && window_valid;
    assign window_ready = !reset && state == IDLE && reserve_ready;
    assign metadata_valid = !reset &&
        (state == TICK || state == COHORT || state == LOW || state == HIGH);
    assign iq_input_valid = !reset && state == IQ && sample_valid;
    assign iq_input_word = sample_word;
    assign sample_take = iq_input_valid && iq_input_ready;
    assign seal_valid = !reset && state == SEAL;
    assign abandon = !reset && state == REJECT;
    assign window_done = abandon || (seal_valid && seal_ready);
    assign window_error = abandon;

    always @* begin
        case (state)
            TICK: metadata_word = tick;
            COHORT: metadata_word = {32'b0, cohort};
            LOW: metadata_word = record[63:0];
            HIGH: metadata_word = record[127:64];
            default: metadata_word = 0;
        endcase
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            lane <= 0;
            sample_index <= 0;
        end else case (state)
            IDLE: if (reserve_valid && reserve_ready) begin
                tick <= window_tick;
                cohort <= window_cohort;
                lane <= 0;
                total <= 0;
                if (window_cohort == 0) state <= REJECT;
                else state <= TICK;
            end
            TICK: if (metadata_ready) state <= COHORT;
            COHORT: if (metadata_ready) state <= LANE;
            LANE: if (lane_ok) begin
                record <= packed_record;
                lane_count <= proposed_count[7:0];
                total <= proposed_total[13:0];
                state <= LOW;
            end else begin
                state <= REJECT;
            end
            LOW: if (metadata_ready) state <= HIGH;
            HIGH: if (metadata_ready) begin
                sample_index <= 0;
                if (lane_count != 0)
                    state <= IQ;
                else if (lane == LANES-1)
                    state <= SEAL;
                else begin
                    lane <= lane + 1'b1;
                    state <= LANE;
                end
            end
            IQ: if (sample_take) begin
                if (sample_index + 9'd1 != lane_count)
                    sample_index <= sample_index + 1'b1;
                else if (lane == LANES-1)
                    state <= SEAL;
                else begin
                    lane <= lane + 1'b1;
                    state <= LANE;
                end
            end
            SEAL: if (seal_ready) state <= IDLE;
            REJECT: state <= IDLE;
            default: state <= IDLE;
        endcase
    end
endmodule
