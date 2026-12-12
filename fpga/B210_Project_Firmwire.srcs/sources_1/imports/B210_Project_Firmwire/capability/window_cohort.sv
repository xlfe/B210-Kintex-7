// SPDX-License-Identifier: LGPL-3.0-or-later
// Keep sparse membership changes in window order. The producer assigns
// the effective window index from the aperture timeline.
module capability_window_cohort #(
    parameter LANES = 8,
    parameter INDEX_BITS = 32,
    parameter DEPTH = 4
)(
    input wire clk, reset,
    input wire change_valid,
    output wire change_ready,
    output wire change_rejected,
    input wire [INDEX_BITS-1:0] change_index,
    input wire [LANES-1:0] change_mask,
    input wire advance,
    output reg [INDEX_BITS-1:0] window_index,
    output wire [LANES-1:0] window_mask
);
    localparam PTR_BITS = DEPTH > 1 ? $clog2(DEPTH) : 1;
    localparam COUNT_BITS = $clog2(DEPTH + 1);
    reg [PTR_BITS-1:0] head, tail;
    reg [COUNT_BITS-1:0] count;
    reg [INDEX_BITS-1:0] indexes [0:DEPTH-1];
    reg [LANES-1:0] masks [0:DEPTH-1];
    reg [INDEX_BITS-1:0] last_index;
    reg [LANES-1:0] active_mask;
    wire due = count != 0 && indexes[head] == window_index;
    wire pop = advance && due;
    wire [INDEX_BITS-1:0] distance = change_index - window_index;
    wire [INDEX_BITS-1:0] order = change_index - last_index;
    // Changes must arrive before the effective window becomes current.
    wire invalid = change_mask == 0 || distance == 0 || distance[INDEX_BITS-1] ||
        (count != 0 && (order == 0 || order[INDEX_BITS-1]));
    assign change_ready = !reset && (invalid || count < DEPTH || pop);
    assign change_rejected = change_valid && change_ready && invalid;
    wire push = change_valid && change_ready && !invalid;
    assign window_mask = due ? masks[head] : active_mask;

    always @(posedge clk) begin
        if (reset) begin
            head <= 0;
            tail <= 0;
            count <= 0;
            window_index <= 0;
            active_mask <= {LANES{1'b1}};
        end else begin
            if (advance)
                window_index <= window_index + 1'b1;
            if (pop) begin
                active_mask <= masks[head];
                head <= head == DEPTH - 1 ? 0 : head + 1'b1;
            end
            if (push) begin
                indexes[tail] <= change_index;
                masks[tail] <= change_mask;
                last_index <= change_index;
                tail <= tail == DEPTH - 1 ? 0 : tail + 1'b1;
            end
            if (push != pop)
                count <= push ? count + 1'b1 : count - 1'b1;
        end
    end
endmodule
