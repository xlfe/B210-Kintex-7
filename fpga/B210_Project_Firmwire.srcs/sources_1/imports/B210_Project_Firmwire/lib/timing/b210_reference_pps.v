// SPDX-License-Identifier: LGPL-3.0-or-later
// Count the reference-derived clock against GNSS PPS independently of
// the selected PPS source. The statistics stay in the measuring domain.
module b210_reference_pps #(
    parameter integer CLOCK_HZ = 100000000
) (
    input wire clk,
    input wire rst,
    input wire gnss_pps,
    output wire [63:0] period_word,
    output wire [63:0] age_word,
    output wire healthy
);
    localparam [31:0] LOW_LIMIT = CLOCK_HZ - CLOCK_HZ / 8;
    localparam [31:0] HIGH_LIMIT = CLOCK_HZ + CLOCK_HZ / 8;
    localparam [31:0] TIMEOUT = CLOCK_HZ + CLOCK_HZ / 2;
    wire level, rise, qualified, valid_interval;
    reg [2:0] sync_ready = 0;
    wire measuring_reset = rst || !sync_ready[2];

    synchronizer reference_gnss_sync
      (.clk(clk), .rst(rst), .in(gnss_pps), .out(level));

    always @(posedge clk)
        if (rst)
            sync_ready <= 0;
        else
            sync_ready <= {sync_ready[1:0], 1'b1};

    b210_pps_monitor monitor
      (.clk(clk), .rst(measuring_reset), .level(level), .rise(rise),
       .period_word(period_word), .age_word(age_word));

    b210_pps_qualifier qualifier
      (.clk(clk), .rst(measuring_reset), .rise(rise),
       .enabled(1'b1), .low_limit(LOW_LIMIT), .high_limit(HIGH_LIMIT),
       .timeout(TIMEOUT), .period(period_word[31:0]), .age(age_word[31:0]),
       .qualified(qualified), .valid_interval(valid_interval));

    // The qualifier updates one cycle after the monitor. Suppress the
    // stale result during that cycle if the new period is out of range.
    assign healthy = !measuring_reset && qualified && age_word[31:0] <= TIMEOUT &&
                     period_word[31:0] >= LOW_LIMIT && period_word[31:0] <= HIGH_LIMIT &&
                     (!rise || valid_interval);
endmodule

// Queue whole observations across the same vendor FIFO used for radio
// control. Changes during a stall coalesce into the next observation.
// The generation still exposes missed periods to the reader.
module b210_reference_readback #(
    parameter integer REFRESH_BITS = 16
) (
    input wire bus_clk, bus_rst, radio_clk, radio_rst,
    input wire [63:0] reference_period_word,
    input wire reference_healthy,
    output reg [63:0] radio_period_word = 0,
    output reg radio_healthy = 0
);
    wire [64:0] current = {reference_healthy, reference_period_word};
    reg [64:0] sent = 0;
    reg tx_valid = 0;
    reg [REFRESH_BITS-1:0] refresh = 0;
    wire tx_ready, rx_valid;
    wire [64:0] received;
    always @(posedge bus_clk) begin
        if (bus_rst) begin
            sent <= 0;
            tx_valid <= 0;
            refresh <= 0;
        end else if (!tx_valid || tx_ready) begin
            // A vendor FIFO can discard the first write during reset
            // recovery. Re-publish even if the observation is unchanged.
            tx_valid <= current != sent || (&refresh);
            sent <= current;
            refresh <= refresh + 1'b1;
        end
    end

    axi_fifo_2clk #(.WIDTH(65), .SIZE(0)) observations
      (.reset(bus_rst), .i_aclk(bus_clk),
       .i_tdata(sent), .i_tvalid(tx_valid && !bus_rst), .i_tready(tx_ready),
       .o_aclk(radio_clk), .o_tdata(received), .o_tvalid(rx_valid), .o_tready(1'b1));

    // A radio-only reset leaves the bus writer running. Drain old
    // entries before publishing anything after the radio clock restarts.
    // The short FIFO holds 32 words and is always ready on this side.
    reg [5:0] drain_age = 0;
    always @(posedge radio_clk) begin
        if (radio_rst) begin
            drain_age <= 0;
            {radio_healthy, radio_period_word} <= 0;
        end else if (!(&drain_age)) begin
            drain_age <= drain_age + 1'b1;
        end else if (rx_valid) begin
            {radio_healthy, radio_period_word} <= received;
        end
    end
endmodule
