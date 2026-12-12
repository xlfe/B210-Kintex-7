// SPDX-License-Identifier: LGPL-3.0-or-later
// Keep begin, IQ, close and abandon in one ordered asynchronous stream.
// reset must meet XPM's write-clock reset requirements. Assert bus_reset
// for the same reset event so the downstream collector flushes too.
module capability_window_event_cdc #(
    parameter FIFO_DEPTH = 32,
    parameter EVENT_WIDTH = 207
)(
    input wire reset, bus_reset, radio_clk, bus_clk,
    input wire radio_valid,
    output wire radio_ready,
    input wire [EVENT_WIDTH-1:0] radio_event,
    output wire bus_valid,
    input wire bus_ready,
    output wire [EVENT_WIDTH-1:0] bus_event
);
    wire full, empty, write_reset_busy, read_reset_busy;

    assign radio_ready = !reset && !write_reset_busy && !full;
    assign bus_valid = !bus_reset && !read_reset_busy && !empty;

    xpm_fifo_async #(
        .CDC_SYNC_STAGES(2), .FIFO_MEMORY_TYPE("distributed"),
        .FIFO_WRITE_DEPTH(FIFO_DEPTH), .WRITE_DATA_WIDTH(EVENT_WIDTH),
        .READ_DATA_WIDTH(EVENT_WIDTH), .READ_MODE("fwft"), .FIFO_READ_LATENCY(0),
        .USE_ADV_FEATURES("0000"), .SIM_ASSERT_CHK(1)
    ) fifo (
        .rst(reset), .wr_clk(radio_clk), .rd_clk(bus_clk),
        .din(radio_event), .wr_en(radio_valid && radio_ready), .full(full),
        .dout(bus_event), .rd_en(bus_valid && bus_ready), .empty(empty),
        .wr_rst_busy(write_reset_busy), .rd_rst_busy(read_reset_busy),
        .sleep(1'b0), .injectdbiterr(1'b0), .injectsbiterr(1'b0),
        .almost_empty(), .almost_full(), .data_valid(), .dbiterr(), .overflow(),
        .prog_empty(), .prog_full(), .rd_data_count(), .sbiterr(), .underflow(),
        .wr_ack(), .wr_data_count()
    );
endmodule

// Opcode [206:205] selects begin (0), IQ (1), close (2), or abandon (3).
// Begin uses [199:136] for the window tick and [31:0] for the cohort mask.
module capability_window_event_decode (
    input wire valid,
    output reg ready,
    input wire [206:0] event_word,
    output reg begin_valid, result_valid, close_valid, abandon,
    input wire begin_ready, result_ready, close_ready,
    output wire [63:0] begin_tick, result_tick,
    output wire [31:0] begin_cohort, result_sequence, result_epoch, result_dropped,
    output wire [4:0] result_lane,
    output wire [7:0] result_flags,
    output wire [31:0] result_iq
);
    assign {result_lane, result_tick, result_sequence, result_epoch,
            result_dropped, result_flags, result_iq} = event_word[204:0];
    assign begin_tick = event_word[199:136];
    assign begin_cohort = event_word[31:0];

    always @* begin
        begin_valid = 0;
        result_valid = 0;
        close_valid = 0;
        abandon = 0;
        case (event_word[206:205])
            0: begin
                begin_valid = valid;
                ready = begin_ready;
            end
            1: begin
                result_valid = valid;
                ready = result_ready;
            end
            2: begin
                close_valid = valid;
                ready = close_ready;
            end
            default: begin
                abandon = valid;
                ready = 1;
            end
        endcase
    end
endmodule
