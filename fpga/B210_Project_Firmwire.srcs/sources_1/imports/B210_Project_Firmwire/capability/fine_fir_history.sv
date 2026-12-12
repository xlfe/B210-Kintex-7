// SPDX-License-Identifier: LGPL-3.0-or-later
// One write and one symmetric tap-pair read per cycle. Job anchors
// are per-lane sample sequence numbers. A stale job never returns IQ.
module capability_fine_fir_history #(
    parameter LANES = 24,
    parameter LANE_BITS = $clog2(LANES)
)(
    input wire clk, reset,
    input wire write_valid,
    input wire [LANE_BITS-1:0] write_lane,
    input wire [31:0] write_epoch, write_iq,
    output wire [31:0] write_sequence,
    input wire read_valid,
    output wire read_ready,
    input wire [LANE_BITS-1:0] read_lane,
    input wire [31:0] read_epoch, read_anchor,
    input wire [4:0] read_pair,
    output reg result_valid,
    input wire result_ready,
    output reg result_stale,
    output wire [31:0] result_a, result_b
);
    localparam ROWS = (1 << LANE_BITS) * 128;
    // One synchronous read port per copy. Both copies receive every write.
    reg [31:0] near_ram [0:ROWS-1], far_ram [0:ROWS-1];
    reg [31:0] next_index [0:LANES-1], epoch [0:LANES-1];
    reg [7:0] filled [0:LANES-1];
    reg [31:0] near_word, far_word;
    reg result_centre;
    wire write_accept = !reset && write_valid && write_lane < LANES;
    assign write_sequence = write_lane < LANES ? next_index[write_lane] : 32'd0;
    wire [31:0] age = next_index[read_lane] - read_anchor - 1'b1;
    wire [6:0] near_index = read_anchor[6:0] - {2'b0, read_pair};
    wire [6:0] far_index = read_anchor[6:0] - (7'd62 - {2'b0, read_pair});
    wire is_same_lane = write_accept && write_lane == read_lane;
    // The oldest possible far tap is 62 samples behind the anchor.
    // Exclude an overwrite or epoch change in the same cycle as a read.
    wire history_ok = read_lane < LANES && epoch[read_lane] == read_epoch &&
        filled[read_lane] >= 63 && age <= (filled[read_lane] - 32'd63) &&
        !(is_same_lane && (write_epoch != read_epoch || age == 65));
    wire take = read_valid && read_ready;
    assign read_ready = !reset && (!result_valid || result_ready);
    assign result_a = result_stale ? 32'd0 : near_word;
    assign result_b = result_stale || result_centre ? 32'd0 : far_word;

    always @(posedge clk) begin
        if (write_accept) begin
            near_ram[{write_lane, write_sequence[6:0]}] <= write_iq;
            far_ram[{write_lane, write_sequence[6:0]}] <= write_iq;
        end
        // Stale reads are masked by result_stale. Keep validation off the RAM enable.
        if (take) begin
            near_word <= near_ram[{read_lane, near_index}];
            far_word <= far_ram[{read_lane, far_index}];
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            result_valid <= 0;
            result_stale <= 0;
            result_centre <= 0;
            for (int lane = 0; lane < LANES; lane++) begin
                next_index[lane] <= 0;
                epoch[lane] <= 0;
                filled[lane] <= 0;
            end
        end else begin
            if (write_accept) begin
                next_index[write_lane] <= write_sequence + 1'b1;
                epoch[write_lane] <= write_epoch;
                if (epoch[write_lane] != write_epoch)
                    filled[write_lane] <= 1;
                else if (filled[write_lane] != 128)
                    filled[write_lane] <= filled[write_lane] + 1'b1;
            end
            if (read_ready) begin
                result_valid <= read_valid;
                if (read_valid) begin
                    result_stale <= !history_ok;
                    result_centre <= read_pair == 31;
                end
            end
        end
    end
endmodule
