// SPDX-License-Identifier: LGPL-3.0-or-later
// Reorder independently delayed lanes into the collector's begin/IQ/close
// stream. Each lane's results arrive in increasing aperture order. The
// caller advances safe_tick only after all earlier results are admitted.
module capability_window_reorder #(
    parameter LANES = 24,
    parameter DEPTH = 16,
    parameter WINDOW_TICKS = 4480,
    parameter RAM_STYLE = "block",
    // Compact timestamps use contiguous windows and limit each
    // admitted aperture to the forward half of the timestamp modulus.
    parameter TICK_BITS = 64,
    parameter PRECHECKED_SAFE = 0,
    parameter PRECOMPUTED_HALF = 0
)(
    input wire clk, reset,
    input wire result_valid,
    output wire result_ready,
    input wire [204:0] result_payload,
    input wire window_valid,
    output wire window_ready,
    input wire [63:0] window_tick, safe_tick, window_half_tick,
    input wire [31:0] window_cohort,
    output reg event_valid,
    input wire event_ready,
    output reg [206:0] event_word,
    output wire discarded
);
    localparam ADDRESS_BITS = DEPTH > 1 ? $clog2(DEPTH) : 1;
    localparam COUNT_BITS = $clog2(DEPTH + 1);
    localparam [63:0] SPAN = 64'(WINDOW_TICKS);
    enum reg [1:0] {IDLE, BEGIN, SCAN, CLOSE} state;
    reg [63:0] start_tick;
    reg [31:0] cohort;
    reg [4:0] lane;

    reg [ADDRESS_BITS-1:0] head [0:LANES-1], tail [0:LANES-1];
    reg [COUNT_BITS-1:0] count [0:LANES-1];
    localparam RECORD_BITS = 136 + TICK_BITS;
    wire [RECORD_BITS-1:0] lane_record [0:LANES-1];
    reg [ADDRESS_BITS-1:0] read_address;
    reg [1:0] read_pipe;
    reg [LANES-1:0] write_pending;
    reg [ADDRESS_BITS-1:0] write_address;
    reg [RECORD_BITS-1:0] write_record;
    reg [RECORD_BITS-1:0] record;
    reg record_valid, classified, record_current, record_discard;
    reg [63:0] expanded_tick;
    wire [4:0] input_lane = result_payload[204:200];

    wire [TICK_BITS-1:0] offset = record[136+:TICK_BITS] - start_tick[TICK_BITS-1:0];
    wire [63:0] signed_offset = {{(64-TICK_BITS){offset[TICK_BITS-1]}}, offset};
    wire has_sample = count[lane] != 0;
    wire head_writing = write_pending[lane] && head[lane] == write_address;
    wire fetch = !reset && state == SCAN && has_sample && !head_writing &&
        !record_valid && !(|read_pipe);
    wire current = state == SCAN && classified && record_current;
    wire remove_old = state == SCAN && classified && record_discard;
    wire pop = remove_old || (current && event_ready);
    wire drop_input, timestamp_fits, window_ordered;
    wire queue_ready = input_lane < LANES && count[input_lane] < DEPTH;
    wire push = !reset && result_valid && queue_ready && timestamp_fits;
    wire [63:0] safe_offset = safe_tick - window_tick;

    if (TICK_BITS < 64) begin : compact
        localparam LOW = TICK_BITS - 1;
        localparam HIGH = 64 - LOW;
        localparam [63:0] HALF_RANGE = 64'd1 << LOW;
        reg opened;
        reg [63:0] next_tick;
        reg [HIGH-1:0] start_high_next, next_high_next;
        wire [63:0] start_plus_half = PRECOMPUTED_HALF ? window_half_tick : window_tick + HALF_RANGE;
        wire [63:0] next_plus_half = start_plus_half + SPAN;
        wire [63:0] earliest = state != IDLE ? start_tick : (opened ? next_tick : window_tick);
        wire [63:0] input_tick = result_payload[199:136];
        wire [63:0] distance = input_tick - earliest;
        assign drop_input = distance[63];

        // The RAM write only needs the short forward-range test.
        // Keep the wide signed comparison on the discard path.
        function automatic fits(input [63:0] stamp, origin, input [HIGH-1:0] high_next);
            if (stamp[LOW-1:0] < origin[LOW-1:0])
                return stamp[63:LOW] == high_next;
            return stamp[63:LOW] == origin[63:LOW];
        endfunction
        assign timestamp_fits = state != IDLE ? fits(input_tick, start_tick, start_high_next)
            : (opened ? fits(input_tick, next_tick, next_high_next)
                      : fits(input_tick, window_tick, start_plus_half[63:LOW]));
        assign window_ordered = !opened || window_tick == next_tick;

        always @(posedge clk) begin
            if (reset) opened <= 0;
            else if (window_valid && window_ready) begin
                opened <= 1;
                next_tick <= window_tick + SPAN;
                start_high_next <= start_plus_half[63:LOW];
                next_high_next <= next_plus_half[63:LOW];
            end
        end
    end else begin : complete_tick
        assign timestamp_fits = 1;
        assign window_ordered = 1;
        assign drop_input = 0;
    end

    assign discarded = !reset && (remove_old || (result_valid && result_ready && drop_input));
    assign window_ready = !reset && state == IDLE && window_ordered &&
        (PRECHECKED_SAFE || (!safe_offset[63] && safe_offset >= SPAN));
    assign result_ready = !reset && input_lane < LANES &&
        (drop_input || (queue_ready && timestamp_fits));

    always @* begin
        event_word = 0;
        event_valid = !reset;
        case (state)
            BEGIN: event_word = {2'd0, 5'd0, start_tick, 104'd0, cohort};
            SCAN: begin
                event_valid = !reset && current;
                event_word = {2'd1, lane, expanded_tick, record[135:0]};
            end
            CLOSE: event_word = {2'd2, 205'd0};
            default: event_valid = 0;
        endcase
    end

    // Register the read pointer and then select from registered lane
    // records. Keep address and data routing off the classifier path.
    for (genvar bank = 0; bank < LANES; bank++) begin : lane_store
        (* ram_style = RAM_STYLE *) reg [RECORD_BITS-1:0] samples [0:DEPTH-1];
        reg [RECORD_BITS-1:0] fetched;
        always @(posedge clk) begin
            if (write_pending[bank])
                samples[write_address] <= write_record;
            if (read_pipe[0] && lane == bank)
                fetched <= samples[read_address];
        end
        assign lane_record[bank] = fetched;
    end

    // Predecode both count transitions from the current count. The
    // late timestamp and lane checks only select which bits toggle.
    for (genvar slot = 0; slot < LANES; slot++) begin : occupancy_count
        wire add = push && input_lane == slot;
        wire remove = pop && lane == slot;
        wire increment = add && !remove;
        wire decrement = remove && !add;
        for (genvar bit_index = 0; bit_index < COUNT_BITS; bit_index++) begin : bits
            wire up_carry, down_carry;
            if (bit_index == 0) begin : lowest
                assign {up_carry, down_carry} = 2'b11;
            end else begin : prefix
                assign up_carry = &count[slot][bit_index-1:0];
                assign down_carry = ~|count[slot][bit_index-1:0];
            end
            always @(posedge clk)
                if (reset) count[slot][bit_index] <= 0;
                else if ((increment && up_carry) || (decrement && down_carry))
                    count[slot][bit_index] <= !count[slot][bit_index];
        end
    end

    always @(posedge clk) begin
        if (push) begin
            write_address <= tail[input_lane];
            write_record <= {result_payload[136+:TICK_BITS], result_payload[135:0]};
        end
        if (fetch) read_address <= head[lane];
        if (read_pipe[1]) record <= lane_record[lane];
    end

    always @(posedge clk) begin
        if (reset) begin
            record_valid <= 0;
            read_pipe <= 0;
            write_pending <= 0;
            classified <= 0;
            state <= IDLE;
            lane <= 0;
            for (int index = 0; index < LANES; index++) begin
                head[index] <= 0;
                tail[index] <= 0;
            end
        end else begin
            read_pipe <= {read_pipe[0], fetch};
            for (int index = 0; index < LANES; index++) begin
                write_pending[index] <= push && input_lane == index;
            end
            if (push) tail[input_lane] <= tail[input_lane] == DEPTH - 1 ? 0 : tail[input_lane] + 1'b1;
            if (pop) head[lane] <= head[lane] == DEPTH - 1 ? 0 : head[lane] + 1'b1;
            case (state)
                IDLE: if (window_valid && window_ready) begin
                    start_tick <= window_tick;
                    cohort <= window_cohort;
                    lane <= 0;
                    state <= BEGIN;
                end
                BEGIN: if (event_ready) state <= SCAN;
                SCAN: begin
                    if (fetch || (|read_pipe) || (has_sample && head_writing && !record_valid)) begin
                        if (read_pipe[1]) record_valid <= 1;
                    end
                    else if (record_valid && !classified) begin
                        classified <= 1;
                        record_current <= signed_offset < SPAN && cohort[lane];
                        record_discard <= signed_offset[63] || (signed_offset < SPAN && !cohort[lane]);
                        expanded_tick <= start_tick + signed_offset;
                    end else if (pop) begin
                        record_valid <= 0;
                        classified <= 0;
                    end else if (!current) begin
                        record_valid <= 0;
                        classified <= 0;
                        if (lane == LANES - 1) state <= CLOSE;
                        else lane <= lane + 1'b1;
                    end
                end
                CLOSE: if (event_ready) state <= IDLE;
            endcase
        end
    end
endmodule
