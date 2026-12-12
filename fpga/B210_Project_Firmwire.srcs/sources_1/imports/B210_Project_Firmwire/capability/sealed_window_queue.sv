// SPDX-License-Identifier: LGPL-3.0-or-later
// Single-clock ring for completed windows and their IQ storage ownership.
module capability_sealed_window_queue #(
    parameter SLOTS = 4,
    parameter META_BITS = 64,
    parameter SLOT_BITS = SLOTS > 1 ? $clog2(SLOTS) : 1
)(
    input wire clk, reset,
    input wire reserve_valid,
    output wire reserve_ready,
    output wire [SLOT_BITS-1:0] reserve_slot,
    input wire seal_valid, abandon,
    output wire seal_ready,
    input wire [META_BITS-1:0] seal_meta,
    output wire head_valid,
    input wire head_ready,
    output wire [SLOT_BITS-1:0] head_slot,
    output wire [META_BITS-1:0] head_meta,
    input wire head_release
);
    reg [META_BITS-1:0] metadata [0:SLOTS-1];
    reg [SLOT_BITS-1:0] read_index, write_index;
    reg [$clog2(SLOTS+1)-1:0] sealed;
    reg writing, claimed;

    wire seal = seal_valid && seal_ready && !abandon;
    wire release_head = !reset && head_release && claimed;
    assign reserve_ready = !reset && !writing && sealed < SLOTS;
    assign reserve_slot = write_index;
    assign seal_ready = !reset && writing;
    assign head_valid = !reset && sealed != 0 && !claimed;
    assign head_slot = read_index;
    assign head_meta = metadata[read_index];

    always @(posedge clk) begin
        if (reset) begin
            read_index <= 0;
            write_index <= 0;
            sealed <= 0;
            writing <= 0;
            claimed <= 0;
        end else begin
            if (reserve_valid && reserve_ready)
                writing <= 1;
            if (writing && (abandon || seal))
                writing <= 0;
            if (seal) begin
                metadata[write_index] <= seal_meta;
                write_index <= write_index == SLOTS-1 ? 0 : write_index + 1'b1;
            end
            if (head_valid && head_ready)
                claimed <= 1;
            if (release_head) begin
                claimed <= 0;
                read_index <= read_index == SLOTS-1 ? 0 : read_index + 1'b1;
            end
            case ({seal,release_head})
                2'b10: sealed <= sealed + 1'b1;
                2'b01: sealed <= sealed - 1'b1;
                default: ;
            endcase
        end
    end
endmodule
