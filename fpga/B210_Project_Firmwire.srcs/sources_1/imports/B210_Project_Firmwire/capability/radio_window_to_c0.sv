// SPDX-License-Identifier: LGPL-3.0-or-later
module capability_radio_window_to_c0 #(
    parameter LANES = 24,
    parameter SAMPLES_PER_LANE = 2,
    parameter SLOTS = 73,
    parameter IQ_WORDS = LANES * SAMPLES_PER_LANE
)(
    input wire radio_clk, bus_clk,
    // Assert both domain resets for the same stream flush.
    input wire radio_reset, bus_reset,
    input wire radio_valid,
    output wire radio_ready,
    input wire [206:0] radio_event,
    output wire result_error, window_error, bridge_error,
    output wire window_release,
    output wire [63:0] c0_tdata,
    output wire c0_tlast, c0_tvalid,
    input wire c0_tready
);
    wire bus_valid, bus_ready;
    wire [206:0] bus_event;
    capability_window_event_cdc crossing (
        .reset(radio_reset), .bus_reset(bus_reset), .radio_clk(radio_clk), .bus_clk(bus_clk),
        .radio_valid(radio_valid), .radio_ready(radio_ready), .radio_event(radio_event),
        .bus_valid(bus_valid), .bus_ready(bus_ready), .bus_event(bus_event));

    wire begin_valid, begin_ready, result_valid, result_ready, close_valid, close_ready;
    wire abandon_collection, abandon;
    wire [63:0] begin_tick, result_tick, window_tick;
    wire [31:0] begin_cohort, result_sequence, result_epoch, result_dropped, result_iq, window_cohort;
    wire [4:0] result_lane, lane;
    wire [7:0] result_flags, sample_index;
    wire [191:0] lane_descriptor;
    wire [31:0] sample_word, iq_input_word;
    wire sample_valid, window_valid, window_ready, window_done;
    wire reserve_valid, reserve_ready, metadata_valid, metadata_ready;
    wire [63:0] metadata_word;
    wire iq_input_valid, iq_input_ready, seal_valid, seal_ready;

    capability_window_event_decode decode (
        .valid(bus_valid), .ready(bus_ready), .event_word(bus_event), .abandon(abandon_collection), .*);
    capability_window_collector #(.LANES(LANES), .SAMPLES_PER_LANE(SAMPLES_PER_LANE)) collector (
        .clk(bus_clk), .reset(bus_reset), .abandon(abandon_collection), .*);
    capability_window_ingress #(.LANES(LANES), .IQ_WORDS(IQ_WORDS)) ingress (
        .clk(bus_clk), .reset(bus_reset), .sample_take(), .*);
    capability_packed_window_to_c0 #(.SLOTS(SLOTS), .LANES(LANES), .IQ_WORDS(IQ_WORDS)) bridge (
        .clk(bus_clk), .reset(bus_reset), .window_error(bridge_error), .*);
endmodule
