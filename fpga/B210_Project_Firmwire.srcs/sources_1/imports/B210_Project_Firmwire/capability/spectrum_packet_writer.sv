// SPDX-License-Identifier: LGPL-3.0-or-later
// One C2DB report at a time. Input codes follow natural bin order,
// with the mean before the optional peak for each bin.
module capability_spectrum_packet_writer #(
    parameter [31:0] SID = 32'h000000c0,
    parameter [31:0] INITIAL_SEQUENCE = 0
)(
    input wire clk, reset,
    input wire report_valid,
    output wire report_ready,
    input wire [63:0] tick_in,
    input wire [31:0] report_in, epoch_in, requested_in, effective_in, dropped_in,
    input wire signed [25:0] mean_offset_in, peak_offset_in,
    input wire [15:0] averages_in,
    input wire channel_in,
    input wire [1:0] fft_in, zoom_in,
    input wire hann_in, wide_in, peak_in, clipped_in,
    input wire code_valid,
    output wire code_ready,
    input wire [15:0] code_in,
    output wire report_done,
    output wire [63:0] c0_tdata,
    output wire c0_tvalid, c0_tlast,
    input wire c0_tready
);
    enum reg [1:0] {IDLE, PLAN, HEADER, PAYLOAD} state;
    reg [63:0] tick;
    reg [31:0] sequence_number, report_number, epoch, requested, effective, dropped;
    reg signed [25:0] mean_offset, peak_offset;
    reg [15:0] averages;
    reg channel;
    reg [1:0] fft, zoom;
    reg hann, wide, peak, clipped;
    reg [12:0] first_bin, chunk_bins;
    reg [13:0] packet_bytes, codes_left;
    reg [3:0] header_index;
    reg [1:0] code_position;
    reg [31:0] payload_word;
    reg payload_valid;
    wire [12:0] bin_total = 13'd512 << fft;
    wire [12:0] bins_left = bin_total - first_bin;
    wire [1:0] byte_shift = {1'b0, wide} + {1'b0, peak};
    wire [12:0] capacity = 13'd8112 >> byte_shift;
    wire [12:0] plan_bins = bins_left < capacity ? bins_left : capacity;
    wire last_chunk = chunk_bins == bins_left;

    reg [31:0] data;
    wire word_valid = !reset && (state == HEADER || (state == PAYLOAD && payload_valid));
    wire word_last = state == PAYLOAD && payload_valid && codes_left == 0;
    wire word_ready;
    wire send_word = word_valid && word_ready;

    assign report_ready = !reset && state == IDLE;
    assign code_ready = !reset && state == PAYLOAD && !payload_valid && codes_left != 0;
    assign report_done = !reset && c0_tvalid && c0_tready && c0_tlast && last_chunk;

    axi_fifo32_to_fifo64 adapter (
        .clk(clk), .reset(reset), .clear(1'b0),
        .i_tdata(data), .i_tuser(2'b00), .i_tlast(word_last),
        .i_tvalid(word_valid), .i_tready(word_ready),
        .o_tdata(c0_tdata), .o_tuser(), .o_tlast(c0_tlast),
        .o_tvalid(c0_tvalid), .o_tready(c0_tready));

    always @* begin
        data = payload_word;
        if (state == HEADER) begin
            case (header_index)
                0: data = {4'h2, sequence_number[11:0], 2'd0, packet_bytes};
                1: data = SID;
                2: data = tick[63:32];
                3: data = tick[31:0];
                4: data = 32'h42443243; // C2DB.
                5: data = sequence_number;
                6: data = report_number;
                7: data = epoch;
                8: data = requested;
                9: data = effective;
                10: data = dropped;
                11: data = {{6{mean_offset[25]}}, mean_offset};
                12: data = {{6{peak_offset[25]}}, peak_offset};
                13: data = {3'b0, chunk_bins, 3'b0, first_bin};
                14: data = {12'b0, clipped, peak, wide, hann, averages};
                15: data = {8'd1, 6'b0, zoom, 6'b0, fft, 7'b0, channel};
            endcase
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            state <= IDLE;
            sequence_number <= INITIAL_SEQUENCE;
            payload_valid <= 0;
        end else case (state)
            IDLE: if (report_valid) begin
                tick <= tick_in;
                report_number <= report_in;
                epoch <= epoch_in;
                requested <= requested_in;
                effective <= effective_in;
                dropped <= dropped_in;
                mean_offset <= mean_offset_in;
                peak_offset <= peak_offset_in;
                averages <= averages_in;
                channel <= channel_in;
                fft <= fft_in;
                zoom <= zoom_in;
                hann <= hann_in;
                wide <= wide_in;
                peak <= peak_in;
                clipped <= clipped_in;
                first_bin <= 0;
                state <= PLAN;
            end
            PLAN: begin
                chunk_bins <= plan_bins;
                packet_bytes <= 14'd64 + ({1'b0, plan_bins} << byte_shift);
                codes_left <= {1'b0, plan_bins} << peak;
                code_position <= 0;
                header_index <= 0;
                state <= HEADER;
            end
            HEADER: if (send_word) begin
                header_index <= header_index + 1'b1;
                if (header_index == 15)
                    state <= PAYLOAD;
            end
            PAYLOAD: begin
                if (code_valid && code_ready) begin
                    codes_left <= codes_left - 1'b1;
                    if (wide)
                        payload_word[16*code_position[0]+:16] <= code_in;
                    else
                        payload_word[8*code_position+:8] <= code_in[7:0];
                    if (code_position == (wide ? 2'd1 : 2'd3)) begin
                        payload_valid <= 1;
                        code_position <= 0;
                    end else
                        code_position <= code_position + 1'b1;
                end
                if (send_word) begin
                    payload_valid <= 0;
                    if (word_last) begin
                        sequence_number <= sequence_number + 1'b1;
                        first_bin <= first_bin + chunk_bins;
                        if (last_chunk) state <= IDLE;
                        else state <= PLAN;
                    end
                end
            end
            default: state <= IDLE;
        endcase
    end
endmodule
