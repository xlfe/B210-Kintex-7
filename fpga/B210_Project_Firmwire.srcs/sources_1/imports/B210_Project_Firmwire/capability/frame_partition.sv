// SPDX-License-Identifier: LGPL-3.0-or-later
// Partition one closed window. Lane storage remains reserved by the caller.
module capability_frame_partition (
    input logic clk, reset,
    input logic window_valid,
    output logic window_ready,
    input logic [31:0] cohort_in,
    input logic [511:0] sample_counts,
    output logic part_valid,
    input logic part_ready,
    output logic [31:0] cohort, present,
    output logic [5:0] part_index, parts,
    output logic [13:0] bytes,
    output logic done, error
);
    localparam int HEADER_BYTES = 48, DESCRIPTOR_BYTES = 24, FRAME_LIMIT = 8176;
    enum logic [1:0] {IDLE, SCAN, FLUSH, EMIT} state;
    logic [511:0] counts;
    logic [4:0] lane;
    logic [31:0] mask;
    logic [13:0] length;
    logic [31:0] masks [0:31];
    logic [13:0] lengths [0:31];
    wire [15:0] samples = counts[16*lane+:16];
    wire [18:0] lane_bytes = DESCRIPTOR_BYTES + {1'b0, samples, 2'b0};
    wire [18:0] combined_bytes = length + lane_bytes;
    wire [31:0] lane_bit = 32'b1 << lane;

    function automatic logic [13:0] align_length(input logic [13:0] n);
        align_length = (n + 14'd7) & 14'h3ff8;
    endfunction

    assign window_ready = state == IDLE;
    assign part_valid = state == EMIT;
    assign present = masks[part_index[4:0]];
    assign bytes = lengths[part_index[4:0]];

    always_ff @(posedge clk) begin
        done <= 0;
        error <= 0;
        if (reset) begin
            state <= IDLE;
            parts <= 0;
            part_index <= 0;
        end else begin
            case (state)
                IDLE: if (window_valid) begin
                    cohort <= cohort_in;
                    counts <= sample_counts;
                    lane <= 0;
                    parts <= 0;
                    part_index <= 0;
                    length <= HEADER_BYTES;
                    mask <= 0;
                    state <= SCAN;
                end
                SCAN: begin
                    lane <= lane + 1'b1;
                    if (lane == 31) state <= FLUSH;
                    if (samples != 0) begin
                        if (!cohort[lane] || lane_bytes + HEADER_BYTES > FRAME_LIMIT) begin
                            // Reject the whole window before any part becomes visible.
                            state <= IDLE;
                            done <= 1;
                            error <= 1;
                        end else if (combined_bytes > FRAME_LIMIT) begin
                            masks[parts[4:0]] <= mask;
                            lengths[parts[4:0]] <= align_length(length);
                            parts <= parts + 1'b1;
                            mask <= lane_bit;
                            length <= HEADER_BYTES + lane_bytes[13:0];
                        end else begin
                            mask <= mask | lane_bit;
                            length <= combined_bytes[13:0];
                        end
                    end
                end
                FLUSH: begin
                    if (mask == 0) begin
                        state <= IDLE;
                        done <= 1;
                    end else begin
                        masks[parts[4:0]] <= mask;
                        lengths[parts[4:0]] <= align_length(length);
                        parts <= parts + 1'b1;
                        state <= EMIT;
                    end
                end
                EMIT: if (part_ready) begin
                    if (part_index + 6'd1 == parts) begin
                        state <= IDLE;
                        done <= 1;
                    end else begin
                        part_index <= part_index + 1'b1;
                    end
                end
            endcase
        end
    end
endmodule
