// SPDX-License-Identifier: LGPL-3.0-or-later
// C0 diagnostic packet source. Events are disposable and never backpressure
// their producer. An exposed packet must finish even if its lease expires.
module b210_extension_probe #(
    parameter LEASE_CYCLES = 1024
) (
    input wire clk,
    input wire reset,
    input wire renew,
    input wire stop,
    input wire event_valid,
    input wire [63:0] event_timestamp,
    input wire [31:0] event_payload,
    output wire active,
    output reg [31:0] dropped,
    output reg [63:0] out_data,
    output wire out_last,
    output wire out_valid,
    input wire out_ready
);
    reg [$clog2(LEASE_CYCLES + 1)-1:0] lease;
    reg [31:0] sequence_number;
    reg [31:0] packet_sequence;
    reg [63:0] packet_timestamp;
    reg [31:0] packet_payload;
    reg [1:0] beat;
    reg pending;

    assign active = !reset && !stop && (renew || lease != 0);
    assign out_last = beat == 2;
    assign out_valid = !reset && pending;
    wire take = out_valid && out_ready;
    wire slot_available = !pending || (take && out_last);

    always @* begin
        case (beat)
            0: out_data = {4'h2, packet_sequence[11:0], 16'd24, 32'h000000C0};
            1: out_data = packet_timestamp;
            default: out_data = {packet_sequence, packet_payload};
        endcase
    end

    always @(posedge clk) begin
        if (reset) begin
            lease <= 0;
            sequence_number <= 0;
            packet_sequence <= 0;
            packet_timestamp <= 0;
            packet_payload <= 0;
            dropped <= 0;
            beat <= 0;
            pending <= 0;
        end else begin
            if (stop)
                lease <= 0;
            else if (renew)
                lease <= LEASE_CYCLES;
            else if (lease != 0)
                lease <= lease - 1'b1;

            if (take) begin
                beat <= out_last ? 2'd0 : beat + 1'b1;
                if (out_last)
                    pending <= 0;
            end

            if (active && event_valid) begin
                sequence_number <= sequence_number + 1'b1;
                if (slot_available) begin
                    packet_sequence <= sequence_number;
                    packet_timestamp <= event_timestamp;
                    packet_payload <= event_payload;
                    pending <= 1;
                end else if (!(&dropped)) begin
                    dropped <= dropped + 1'b1;
                end
            end
        end
    end
endmodule
