// SPDX-License-Identifier: LGPL-3.0-or-later
// Bridge one sealed window to the existing C0 64-bit packet interface.
module capability_window_to_c0 #(
    parameter [31:0] INITIAL_SEQUENCE = 0
)(
    input wire clk, reset,
    input wire window_valid,
    output wire window_ready,
    input wire [63:0] window_tick,
    input wire [31:0] window_cohort,
    input wire [511:0] sample_counts,
    input wire [2047:0] first_ticks,
    output wire [4:0] lane,
    input wire [191:0] descriptor,
    output wire [15:0] sample_index,
    input wire [31:0] iq_word,
    input wire iq_valid,
    output wire iq_take,
    output wire iq_request,
    output wire window_release,
    output wire window_error,
    output wire [63:0] c0_tdata,
    output wire c0_tlast, c0_tvalid,
    input wire c0_tready
);
    reg active, part_busy, final_part;
    reg [63:0] sealed_tick;
    reg [31:0] sequence_number;
    wire partition_ready, part_valid, part_ready, partition_done, partition_error;
    wire [31:0] cohort, present;
    wire [5:0] part_index, parts;
    wire [13:0] bytes;
    wire [31:0] word_data;
    wire word_valid, word_last, word_ready;
    wire accept_part = part_valid && part_ready;
    wire accept_last = c0_tvalid && c0_tlast && c0_tready;
    reg [63:0] first_tick;
    reg [4:0] tick_lane;
    reg scanning_ticks, have_tick;
    wire writer_ready;
    wire [63:0] candidate_tick = first_ticks[64*tick_lane+:64];

    // Search one lane per cycle. The partitioner holds this part,
    // and the queue owner holds the descriptors, until acceptance.
    assign part_ready = have_tick && writer_ready && !part_busy;
    always @(posedge clk) begin
        if (reset) begin
            scanning_ticks <= 0;
            have_tick <= 0;
        end else if (accept_part) begin
            have_tick <= 0;
        end else if (scanning_ticks) begin
            if (present[tick_lane] && candidate_tick < first_tick)
                first_tick <= candidate_tick;
            tick_lane <= tick_lane + 1'b1;
            if (tick_lane == 31) begin
                scanning_ticks <= 0;
                have_tick <= 1;
            end
        end else if (!have_tick && part_valid && writer_ready) begin
            first_tick <= 64'hffffffffffffffff;
            tick_lane <= 0;
            scanning_ticks <= 1;
        end
    end

    assign window_ready = !reset && !active && partition_ready;
    assign window_release = !reset && active && ((accept_last && final_part)
                            || (partition_done && (partition_error || parts == 0)));
    assign window_error = !reset && active && partition_error;

    always @(posedge clk) begin
        if (reset) begin
            active <= 0;
            part_busy <= 0;
            final_part <= 0;
            sequence_number <= INITIAL_SEQUENCE;
        end else begin
            if (window_valid && window_ready) begin
                active <= 1;
                sealed_tick <= window_tick;
            end
            if (accept_part) begin
                part_busy <= 1;
                final_part <= part_index + 6'd1 == parts;
            end
            if (accept_last) begin
                part_busy <= 0;
                sequence_number <= sequence_number + 1'b1;
            end
            if (window_release)
                active <= 0;
        end
    end

    capability_frame_partition partition (
        .clk(clk), .reset(reset), .window_valid(window_valid && window_ready),
        .window_ready(partition_ready), .cohort_in(window_cohort), .sample_counts(sample_counts),
        .part_valid(part_valid), .part_ready(part_ready), .cohort(cohort), .present(present),
        .part_index(part_index), .parts(parts), .bytes(bytes), .done(partition_done), .error(partition_error));

    capability_frame_writer writer (
        .clk(clk), .reset(reset), .part_valid(part_valid && have_tick && !part_busy), .part_ready(writer_ready),
        .sequence_in(sequence_number), .cohort_in(cohort), .present_in(present),
        .window_tick_in(sealed_tick), .first_tick_in(first_tick), .part_index_in(part_index),
        .part_count_in(parts), .bytes_in(bytes), .lane(lane), .descriptor(descriptor),
        .sample_index(sample_index), .iq_word(iq_word), .iq_valid(iq_valid), .iq_take(iq_take), .iq_request(iq_request),
        .data(word_data), .valid(word_valid), .last(word_last), .ready(word_ready), .frame_done());

    // A shift-register FIFO lets the serial IQ reader keep working
    // through short stalls while preserving the external TLAST handshake.
    localparam BEAT_DEPTH = 32;
    reg [5:0] beat_count;
    (* shreg_extract = "yes" *) reg [64:0] beats [0:BEAT_DEPTH-1];
    wire [4:0] head = beat_count[4:0] - 1'b1;
    wire [63:0] next_data;
    wire next_last, next_valid;
    wire pop = c0_tvalid && c0_tready;
    wire next_ready = !reset && (beat_count < BEAT_DEPTH || pop);
    wire push = next_valid && next_ready;

    assign c0_tvalid = !reset && beat_count != 0;
    assign {c0_tlast, c0_tdata} = beats[head];

    always @(posedge clk) begin
        if (reset)
            beat_count <= 0;
        else if (push != pop)
            beat_count <= push ? beat_count + 1'b1 : beat_count - 1'b1;
        if (push) begin
            beats[0] <= {next_last, next_data};
            for (int n = 1; n < BEAT_DEPTH; n++)
                beats[n] <= beats[n-1];
        end
    end

    axi_fifo32_to_fifo64 width_adapter (
        .clk(clk), .reset(reset), .clear(1'b0),
        .i_tdata(word_data), .i_tuser(2'b00), .i_tlast(word_last),
        .i_tvalid(word_valid), .i_tready(word_ready), .o_tdata(next_data), .o_tuser(),
        .o_tlast(next_last), .o_tvalid(next_valid), .o_tready(next_ready));
endmodule
