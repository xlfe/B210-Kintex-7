// SPDX-License-Identifier: LGPL-3.0-or-later
// Arbitrate whole reports from the two radios. When the lease stops,
// finish the current stream and discard queued reports at bin boundaries.
module b210_spectrum_bus (
    input wire clk, reset, enabled,
    input wire [1:0] report_valid,
    output wire [1:0] report_ready,
    input wire [195:0] report_meta,
    input wire [63:0] report_sequence, report_dropped,
    input wire [1:0] bin_valid,
    output wire [1:0] bin_ready,
    input wire [75:0] bin_mean, bin_peak,
    output wire busy,
    output wire [63:0] out_data,
    output wire out_valid, out_last,
    input wire out_ready
);
    reg selected, prefer_radio, discarding;
    reg [9:0] discarded_bins;
    wire pick = report_valid[prefer_radio] ? prefer_radio : !prefer_radio;
    wire selected_report_valid = report_valid[pick];
    wire packet_ready, packet_busy, packet_bin_ready;
    wire discard_start = !reset && !enabled && !packet_busy && !discarding && selected_report_valid;
    wire take_report = selected_report_valid && (packet_ready || discard_start);
    wire [97:0] next_meta = pick ? report_meta[195:98] : report_meta[97:0];
    wire [31:0] next_sequence = pick ? report_sequence[63:32] : report_sequence[31:0];
    wire [31:0] next_drop_count = pick ? report_dropped[63:32] : report_dropped[31:0];
    wire consume_bin = !reset && (packet_bin_ready || discarding);

    assign report_ready = take_report ? (pick ? 2'b10 : 2'b01) : 2'b00;
    assign bin_ready = consume_bin ? (selected ? 2'b10 : 2'b01) : 2'b00;
    assign busy = packet_busy || discarding || (|report_valid);

    b210_spectrum_packetiser packetiser (
        .clk(clk), .reset(reset), .enabled(enabled && !discarding),
        .report_valid(selected_report_valid), .report_ready(packet_ready),
        .report_channel(pick), .report_tick(next_meta[97:34]), .report_tag(next_meta[33:2]),
        .report_flags(next_meta[1:0]), .report_sequence(next_sequence),
        .report_dropped(next_drop_count), .report_average_log2(5'd9),
        .bin_valid(bin_valid[selected]), .bin_ready(packet_bin_ready),
        .bin_mean(selected ? bin_mean[75:38] : bin_mean[37:0]),
        .bin_peak(selected ? bin_peak[75:38] : bin_peak[37:0]),
        .busy(packet_busy), .out_data(out_data), .out_valid(out_valid),
        .out_last(out_last), .out_ready(out_ready)
    );

    always @(posedge clk)
        if (reset) begin
            selected <= 0;
            prefer_radio <= 0;
            discarding <= 0;
            discarded_bins <= 0;
        end else begin
            if (take_report) begin
                selected <= pick;
                prefer_radio <= !pick;
                discarding <= discard_start;
                discarded_bins <= 0;
            end
            if (discarding && bin_valid[selected]) begin
                discarded_bins <= discarded_bins + 1'b1;
                if (&discarded_bins)
                    discarding <= 0;
            end
        end
endmodule
