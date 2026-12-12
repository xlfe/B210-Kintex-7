// SPDX-License-Identifier: LGPL-3.0-or-later
// One part at a time, in GPIF 32-bit word order. The caller keeps the
// sealed descriptors and samples reserved until frame_done.
module capability_frame_writer (
    input logic clk, reset,
    input logic part_valid,
    output logic part_ready,
    input logic [31:0] sequence_in, cohort_in, present_in,
    input logic [63:0] window_tick_in, first_tick_in,
    input logic [5:0] part_index_in, part_count_in,
    input logic [13:0] bytes_in,
    output logic [4:0] lane,
    input logic [191:0] descriptor,
    output logic [15:0] sample_index,
    input logic [31:0] iq_word,
    input logic iq_valid,
    output logic iq_take,
    output logic iq_request,
    output logic [31:0] data,
    output logic valid, last,
    input logic ready,
    output logic frame_done
);
    enum logic [2:0] {IDLE, HEADER, DESCRIPTORS, SAMPLES, PADDING} state;
    logic [31:0] sequence_number, cohort, present;
    logic [63:0] window_tick, first_tick;
    logic [5:0] part_index, part_count;
    logic [13:0] bytes;
    logic [11:0] words_sent;
    logic [3:0] header_index;
    logic [2:0] descriptor_index;

    assign part_ready = state == IDLE;
    assign last = valid && words_sent + 12'd1 == bytes[13:2];
    assign iq_request = state == SAMPLES && present[lane];
    assign iq_take = state == SAMPLES && present[lane] && valid && ready;
    assign frame_done = valid && last && ready;

    always @* begin
        data = 0;
        valid = 0;
        case (state)
            HEADER: begin
                valid = 1;
                case (header_index)
                    0: data = {4'h2, sequence_number[11:0], 2'd0, bytes};
                    1: data = 32'h000000c0;
                    2: data = first_tick[63:32];
                    3: data = first_tick[31:0];
                    4: data = sequence_number;
                    5: data = 32'h584d3243;
                    6: data = window_tick[31:0];
                    7: data = window_tick[63:32];
                    8: data = cohort;
                    9: data = present;
                    10: data = {10'd0, part_count, 10'd0, part_index};
                    11: data = 1;
                    default: data = 0;
                endcase
            end
            DESCRIPTORS: begin
                valid = present[lane];
                data = descriptor[32*descriptor_index+:32];
            end
            SAMPLES: begin
                valid = present[lane] && iq_valid;
                data = iq_word;
            end
            PADDING: valid = 1;
            default: ;
        endcase
    end

    always_ff @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            lane <= 0;
            sample_index <= 0;
        end else begin
            case (state)
                IDLE: if (part_valid) begin
                    sequence_number <= sequence_in;
                    cohort <= cohort_in;
                    present <= present_in;
                    window_tick <= window_tick_in;
                    first_tick <= first_tick_in;
                    part_index <= part_index_in;
                    part_count <= part_count_in;
                    bytes <= bytes_in;
                    words_sent <= 0;
                    header_index <= 0;
                    descriptor_index <= 0;
                    lane <= 0;
                    sample_index <= 0;
                    state <= HEADER;
                end
                HEADER: if (ready && valid) begin
                    header_index <= header_index + 1'b1;
                    if (header_index == 11) state <= DESCRIPTORS;
                end
                DESCRIPTORS: if (!present[lane] || (ready && valid && descriptor_index == 5)) begin
                    descriptor_index <= 0;
                    lane <= lane + 1'b1;
                    if (lane == 31) state <= SAMPLES;
                end else if (ready && valid) begin
                    descriptor_index <= descriptor_index + 1'b1;
                end
                SAMPLES: if (!present[lane] || (iq_take && sample_index + 16'd1 == descriptor[175:160])) begin
                    sample_index <= 0;
                    lane <= lane + 1'b1;
                    if (lane == 31) state <= PADDING;
                end else if (iq_take) begin
                    sample_index <= sample_index + 1'b1;
                end
                default: ;
            endcase
            if (valid && ready) words_sent <= words_sent + 1'b1;
            if (frame_done) state <= IDLE;
        end
    end
endmodule
