// SPDX-License-Identifier: LGPL-3.0-or-later
// Serialize one reserved spectrum report into eight C0 CHDR packets.
// The output is in AXI word order. The FX3 width converter sends the
// high 32 bits first, with little-endian bytes on the USB endpoint.
module b210_spectrum_packetiser #(
    parameter [31:0] FIRST_PACKET_SEQUENCE = 0
) (
    input wire clk, reset, enabled,
    input wire report_valid,
    output wire report_ready,
    input wire report_channel,
    input wire [31:0] report_sequence, report_tag, report_dropped,
    input wire [63:0] report_tick,
    input wire [4:0] report_average_log2,
    input wire [1:0] report_flags,
    input wire bin_valid,
    output wire bin_ready,
    input wire [37:0] bin_mean, bin_peak,
    output wire busy,
    output reg [63:0] out_data,
    output wire out_valid, out_last,
    input wire out_ready
);
    localparam [31:0] SPECTRUM_MAGIC = 32'h50533243;
    localparam [15:0] PACKET_BYTES = 16'd2096;
    localparam [8:0] END_BEAT = 9'd261;
    reg active, channel;
    reg [2:0] chunk;
    reg [8:0] beat;
    reg [31:0] packet_sequence, sequence_latched, tag, dropped;
    reg [63:0] tick;
    reg [4:0] average_log2;
    reg [1:0] flags;
    wire header = beat < 6;
    wire [15:0] first_bin = {6'd0, chunk, 7'd0};
    wire [37:0] power = beat[0] ? bin_peak : bin_mean;

    assign busy = active;
    assign report_ready = !reset && enabled && !active;
    assign out_valid = !reset && active && (header || bin_valid);
    assign out_last = active && beat == END_BEAT;
    assign bin_ready = !reset && active && !header && beat[0] && out_ready;

    always @* begin
        case (beat)
            0: out_data = {4'h2, packet_sequence[11:0], PACKET_BYTES, 32'h000000c0};
            1: out_data = tick;
            2: out_data = {packet_sequence, SPECTRUM_MAGIC};
            3: out_data = {sequence_latched, tag};
            4: out_data = {14'd0, flags, 3'd0, average_log2, 7'd0, channel,
                           16'd128, first_bin};
            5: out_data = {dropped, 32'd0};
            default: out_data = {power[31:0], 26'd0, power[37:32]};
        endcase
    end

    always @(posedge clk)
        if (reset) begin
            active <= 0;
            chunk <= 0;
            beat <= 0;
            packet_sequence <= FIRST_PACKET_SEQUENCE;
        end else begin
            if (report_valid && report_ready) begin
                active <= 1;
                chunk <= 0;
                beat <= 0;
                channel <= report_channel;
                sequence_latched <= report_sequence;
                tag <= report_tag;
                dropped <= report_dropped;
                tick <= report_tick;
                average_log2 <= report_average_log2;
                flags <= report_flags;
            end
            if (out_valid && out_ready) begin
                if (out_last) begin
                    packet_sequence <= packet_sequence + 1'b1;
                    beat <= 0;
                    chunk <= chunk + 1'b1;
                    if (&chunk)
                        active <= 0;
                end else begin
                    beat <= beat + 1'b1;
                end
            end
        end
endmodule
