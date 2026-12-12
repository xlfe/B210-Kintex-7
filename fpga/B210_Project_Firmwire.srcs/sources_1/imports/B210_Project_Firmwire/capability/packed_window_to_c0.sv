// SPDX-License-Identifier: LGPL-3.0-or-later
// For each reserved window, submit metadata in RAM word order and IQ in
// ascending lane order. The two input streams can progress independently.
module capability_packed_window_to_c0 #(
    parameter SLOTS = 73,
    parameter LANES = 24,
    parameter IQ_WORDS = 48
)(
    input wire clk, reset,
    input wire reserve_valid,
    output wire reserve_ready,
    input wire metadata_valid,
    output wire metadata_ready,
    input wire [63:0] metadata_word,
    input wire iq_input_valid,
    output wire iq_input_ready,
    input wire [31:0] iq_input_word,
    input wire seal_valid, abandon,
    output wire seal_ready,
    output wire window_release, window_error,
    output wire [63:0] c0_tdata,
    output wire c0_tlast, c0_tvalid,
    input wire c0_tready
);
    localparam SLOT_BITS = SLOTS > 1 ? $clog2(SLOTS) : 1;
    localparam META_WORDS = 2 * (LANES + 1);
    localparam META_COUNT_BITS = $clog2(META_WORDS + 1);
    localparam META_ADDRESS_BITS = $clog2(SLOTS * META_WORDS);
    localparam IQ_COUNT_BITS = $clog2(IQ_WORDS + 1);
    localparam IQ_ADDRESS_BITS = SLOTS * IQ_WORDS > 1 ? $clog2(SLOTS * IQ_WORDS) : 1;

    wire [SLOT_BITS-1:0] write_slot, read_slot;
    wire reserved, head_valid;
    reg [META_COUNT_BITS-1:0] metadata_written, requested, received;
    reg [IQ_COUNT_BITS-1:0] iq_written;
    wire [IQ_COUNT_BITS-1:0] sealed_iq_count;
    wire bridge_release, bridge_error, bridge_ready;
    enum reg [1:0] {IDLE, SCAN, SEND, STREAM} state;
    reg [13:0] sample_total; // Up to 32 lanes of 255 samples.
    reg bad_timestamp;
    wire start_read = head_valid && state == IDLE;
    wire invalid_window = state == SEND && (bad_timestamp || sample_total != sealed_iq_count);

    assign metadata_ready = reserved && !abandon && metadata_written < META_WORDS;
    assign iq_input_ready = reserved && !abandon && iq_written < IQ_WORDS;
    // Complete the IQ and metadata writes before sealing on a later edge.
    assign seal_ready = reserved && !abandon && metadata_written == META_WORDS && !iq_input_valid;
    assign window_release = bridge_release || invalid_window;
    assign window_error = bridge_error || invalid_window;

    capability_sealed_window_queue #(.SLOTS(SLOTS), .META_BITS(IQ_COUNT_BITS)) queue (
        .clk(clk), .reset(reset), .reserve_valid(reserve_valid), .reserve_ready(reserve_ready),
        .reserve_slot(write_slot), .seal_valid(seal_valid && seal_ready), .abandon(abandon),
        .seal_ready(reserved), .seal_meta(iq_written), .head_valid(head_valid),
        .head_ready(start_read), .head_slot(read_slot), .head_meta(sealed_iq_count),
        .head_release(window_release));

    wire [META_ADDRESS_BITS-1:0] metadata_write_address = write_slot * META_WORDS + metadata_written;
    wire [META_ADDRESS_BITS-1:0] metadata_read_address = read_slot * META_WORDS + requested;
    wire metadata_read_ready, metadata_read_valid;
    wire [63:0] metadata_read_word;
    wire metadata_request = state == SCAN && requested < META_WORDS;

    capability_metadata_ram #(.SLOTS(SLOTS), .LANES(LANES)) metadata (
        .clk(clk), .reset(reset), .write_enable(metadata_ready && metadata_valid),
        .write_address(metadata_write_address), .write_word(metadata_word),
        .read_request(metadata_request), .read_ready(metadata_read_ready),
        .read_address(metadata_read_address), .read_valid(metadata_read_valid),
        .read_word(metadata_read_word), .read_take(state == SCAN));

    reg [63:0] tick, low_record;
    reg [31:0] cohort;
    reg [4:0] scan_lane;
    reg [127:0] records [0:31];
    reg [IQ_COUNT_BITS-1:0] bases [0:31];
    reg [511:0] counts;
    reg [2047:0] first_ticks;
    wire [4:0] lane;
    wire [15:0] sample_index;
    wire [191:0] descriptor;
    wire [7:0] scan_count = metadata_read_word[52:45];
    wire [12:0] scan_delta = metadata_read_word[44:32];

    capability_unpack_lane_metadata unpack (
        .window_tick(tick), .lane(lane), .record(records[lane]), .descriptor(descriptor));

    always @(posedge clk) begin
        if (reserve_valid && reserve_ready) begin
            metadata_written <= 0;
            iq_written <= 0;
        end
        if (metadata_valid && metadata_ready)
            metadata_written <= metadata_written + 1'b1;
        if (iq_input_valid && iq_input_ready)
            iq_written <= iq_written + 1'b1;

        if (reset)
            state <= IDLE;
        else case (state)
            IDLE: if (start_read) begin
                state <= SCAN;
                requested <= 0;
                received <= 0;
                scan_lane <= 0;
                sample_total <= 0;
                bad_timestamp <= 0;
                counts <= 0;
            end
            SCAN: begin
                if (metadata_request && metadata_read_ready)
                    requested <= requested + 1'b1;
                if (metadata_read_valid) begin
                    received <= received + 1'b1;
                    if (received == 0)
                        tick <= metadata_read_word;
                    else if (received == 1)
                        cohort <= metadata_read_word[31:0];
                    else if (!received[0])
                        low_record <= metadata_read_word;
                    else begin
                        if (scan_count != 0 && (scan_delta >= 4480 ||
                            tick + {51'b0, scan_delta} < tick))
                            bad_timestamp <= 1;
                        records[scan_lane] <= {metadata_read_word, low_record};
                        bases[scan_lane] <= sample_total;
                        counts[16*scan_lane+:16] <= {8'b0, scan_count};
                        first_ticks[64*scan_lane+:64] <= tick + {51'b0, scan_delta};
                        sample_total <= sample_total + {6'b0, scan_count};
                        scan_lane <= scan_lane + 1'b1;
                    end
                    if (received == META_WORDS-1)
                        state <= SEND;
                end
            end
            SEND: if (invalid_window)
                state <= IDLE;
            else if (bridge_ready)
                state <= STREAM;
            STREAM: if (bridge_release)
                state <= IDLE;
            default: state <= IDLE;
        endcase
    end

    (* ram_style = "block" *) reg [31:0] iq [0:SLOTS*IQ_WORDS-1];
    wire [IQ_ADDRESS_BITS-1:0] iq_write_address = write_slot * IQ_WORDS + iq_written;
    wire [IQ_ADDRESS_BITS-1:0] iq_read_address = read_slot * IQ_WORDS + bases[lane] + sample_index;
    reg [31:0] iq_word;
    reg iq_valid;
    wire iq_take, iq_request;

    always @(posedge clk) begin
        if (iq_input_valid && iq_input_ready)
            iq[iq_write_address] <= iq_input_word;
        if (reset || iq_take || window_release)
            iq_valid <= 0;
        else if (iq_request && !iq_valid) begin
            iq_word <= iq[iq_read_address];
            iq_valid <= 1;
        end
    end

    capability_window_to_c0 bridge (
        .clk(clk), .reset(reset), .window_valid(state == SEND && !invalid_window),
        .window_ready(bridge_ready), .window_tick(tick), .window_cohort(cohort),
        .sample_counts(counts), .first_ticks(first_ticks), .lane(lane), .descriptor(descriptor),
        .sample_index(sample_index), .iq_word(iq_word), .iq_valid(iq_valid),
        .iq_request(iq_request), .iq_take(iq_take),
        .window_release(bridge_release), .window_error(bridge_error),
        .c0_tdata(c0_tdata), .c0_tlast(c0_tlast), .c0_tvalid(c0_tvalid), .c0_tready(c0_tready));
endmodule
