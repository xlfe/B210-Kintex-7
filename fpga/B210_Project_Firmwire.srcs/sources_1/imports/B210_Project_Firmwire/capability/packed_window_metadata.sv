// SPDX-License-Identifier: LGPL-3.0-or-later
// The queue owns slot lifetime and excludes reads from an unsealed slot.
// Word order per slot is tick, cohort, then two words per configured lane.
module capability_metadata_ram #(
    parameter SLOTS = 73,
    parameter LANES = 24,
    parameter ADDRESS_BITS = $clog2(2 * SLOTS * (LANES + 1))
)(
    input wire clk, reset,
    input wire write_enable,
    input wire [ADDRESS_BITS-1:0] write_address,
    input wire [63:0] write_word,
    input wire read_request,
    output wire read_ready,
    input wire [ADDRESS_BITS-1:0] read_address,
    output reg [63:0] read_word,
    output reg read_valid,
    input wire read_take
);
    localparam WORDS = 2 * SLOTS * (LANES + 1);
    (* ram_style = "block" *) reg [63:0] memory [0:WORDS-1];

    assign read_ready = !reset && (!read_valid || read_take);

    always @(posedge clk) begin
        if (!reset && write_enable && write_address < WORDS)
            memory[write_address] <= write_word;
        if (reset)
            read_valid <= 0;
        else if (read_ready) begin
            read_valid <= read_request && read_address < WORDS;
            if (read_request && read_address < WORDS)
                read_word <= memory[read_address];
        end
    end
endmodule

module capability_pack_lane_metadata (
    input wire [63:0] window_tick,
    input wire [191:0] descriptor,
    output wire [127:0] record,
    output wire fits
);
    wire [63:0] first_tick = descriptor[127:64];
    wire [63:0] delta = first_tick - window_tick;
    wire [15:0] count = descriptor[175:160];

    assign fits = count == 0 ||
        (count <= 255 && first_tick >= window_tick && delta < 4480);
    assign record = {3'b0, descriptor[191:184], count[7:0], delta[12:0],
                     descriptor[159:128], descriptor[63:0]};
endmodule

module capability_unpack_lane_metadata (
    input wire [63:0] window_tick,
    input wire [4:0] lane,
    input wire [127:0] record,
    output wire [191:0] descriptor
);
    wire [63:0] first_tick = window_tick + {51'b0, record[108:96]};

    assign descriptor = {record[124:117], 3'b0, lane, 8'b0, record[116:109],
                         record[95:64], first_tick, record[63:0]};
endmodule
