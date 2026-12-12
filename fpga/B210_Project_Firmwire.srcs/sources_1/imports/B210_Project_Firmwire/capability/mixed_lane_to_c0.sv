// SPDX-License-Identifier: LGPL-3.0-or-later
module capability_mixed_lane_to_c0 (
    input wire radio_clk, radio_rst, fast_clk, fast_rst, bus_clk, bus_rst,
    input wire lease, radio_lease,
    input wire [23:0] iq,
    input wire [63:0] tick,
    input wire [40:0] settings_write,
    output reg [191:0] settings_readback,
    output wire [63:0] out_data,
    output wire out_last, out_valid,
    input wire out_ready
);
    localparam [23:0] CEILINGS = {3'd6, 3'd6, 3'd3, 3'd0, 3'd6, 3'd6, 3'd3, 3'd0};
    wire [87:0] incoming;
    reg [87:0] sample;
    wire sample_ready, sample_available, start_ready;
    reg resident, start_delay, start_pending, sample_valid;
    reg [1:0] cooldown;
    wire start_valid = start_pending && !resident;
    wire take_sample = sample_available && start_delay && cooldown == 0;
    wire [63:0] sample_tick = sample[87:24];
    reg [63:0] first_window_tick;
    wire signed [11:0] sample_i = sample[23:12], sample_q = sample[11:0];
    reg radio_started;
    always @(posedge radio_clk)
        if (radio_rst) radio_started <= 0;
        else if (radio_lease) radio_started <= 1;

    capability_window_event_cdc #(.EVENT_WIDTH(88)) samples (
        .reset(radio_rst), .bus_reset(fast_rst),
        .radio_clk(radio_clk), .bus_clk(fast_clk),
        .radio_valid(radio_started), .radio_ready(sample_ready), .radio_event({tick, iq}),
        .bus_valid(sample_available), .bus_ready(take_sample), .bus_event(incoming)
    );
    always @(posedge fast_clk) begin
        if (fast_rst) begin
            resident <= 0;
            start_delay <= 0;
            start_pending <= 0;
            sample_valid <= 0;
            cooldown <= 0;
        end else begin
            // Hold the first FIFO record until the window engine accepts
            // its tick. Cut FIFO ready/reset fanout before the lane banks.
            start_pending <= sample_available && !resident;
            if (sample_available && !resident)
                first_window_tick <= incoming[87:24];
            if (start_valid && start_ready)
                resident <= 1;
            start_delay <= resident;
            sample_valid <= take_sample;
            if (take_sample) begin
                sample <= incoming;
                cooldown <= 3;
            end else if (cooldown != 0)
                cooldown <= cooldown - 1'b1;
        end
    end

    wire [7:0] address;
    wire [31:0] data;
    wire write, command_ready;
    wire [7:0] radio_address = settings_write[39:32];
    wire lane_write = settings_write[40] && radio_address >= 61 && radio_address <= 64;
    capability_window_event_cdc #(.EVENT_WIDTH(40)) commands (
        .reset(radio_rst), .bus_reset(fast_rst),
        .radio_clk(radio_clk), .bus_clk(fast_clk),
        .radio_valid(lane_write), .radio_ready(command_ready), .radio_event(settings_write[39:0]),
        .bus_valid(write), .bus_ready(1'b1), .bus_event({address, data})
    );

    wire [7:0] control_configure, pending;
    wire [7:0][2:0] control_rates;
    wire [7:0][31:0] control_phases;
    wire [7:0][3:0] control_profiles;
    reg [7:0] configure;
    reg [7:0][2:0] rate_indices;
    reg [7:0][31:0] phase_steps;
    reg [7:0][3:0] profiles;
    wire [63:0] bank_status, lane_status, lane_phase_status;
    wire rejected;
    capability_lane_user_settings #(
        .LANES(8), .RATE_CEILINGS(CEILINGS), .SLOWEST_RATE_INDEX(6), .CONFIGURE_INITIAL(1)
    ) control (
        .clk(fast_clk), .reset(fast_rst), .start(start_valid && start_ready),
        .configure(control_configure), .rate_indices(control_rates),
        .phase_steps(control_phases), .profiles(control_profiles), .*
    );
    // Start each lane update with a registered pulse and its matching
    // values. The four-clock sample cadence leaves an idle cycle here.
    always @(posedge fast_clk) begin
        configure <= fast_rst ? 8'd0 : control_configure;
        rate_indices <= control_rates;
        phase_steps <= control_phases;
        profiles <= control_profiles;
    end

    wire [191:0] snapshot = {lane_phase_status, lane_status, bank_status};
    reg [191:0] sent_status;
    wire status_ready, status_valid;
    wire [191:0] received_status;
    wire status_changed = snapshot != sent_status;
    capability_window_event_cdc #(.EVENT_WIDTH(192)) readbacks (
        .reset(fast_rst), .bus_reset(radio_rst),
        .radio_clk(fast_clk), .bus_clk(radio_clk),
        .radio_valid(status_changed), .radio_ready(status_ready), .radio_event(snapshot),
        .bus_valid(status_valid), .bus_ready(1'b1), .bus_event(received_status)
    );
    always @(posedge fast_clk)
        if (fast_rst) sent_status <= 0;
        else if (status_changed && status_ready) sent_status <= snapshot;
    reg transport_lost;
    always @(posedge radio_clk) begin
        if (radio_rst) begin
            transport_lost <= 0;
            settings_readback <= 0;
        end else begin
            if ((radio_started && !sample_ready) || (lane_write && !command_ready))
                transport_lost <= 1;
            if (status_valid) settings_readback <= received_status;
            if (transport_lost) settings_readback[32] <= 1;
        end
    end

    wire event_valid, event_ready;
    wire [206:0] event_word;
    capability_tuned_bank_windows #(.LANES(8), .BANKS(4), .DEPTH(1536), .TICK_BITS(20)) windows (
        .clk(fast_clk), .reset(fast_rst),
        .enabled_lanes(8'hff), .departure_armed(8'd0), .departure_cutoff(512'd0),
        .departure_drained(), .change_valid(1'b0), .change_ready(), .change_rejected(),
        .change_index(32'd0), .change_mask(8'hff), .coarse_overrun(), .dropped_total(),
        .discarded(), .*
    );
    wire packet_valid, packet_ready;
    reg packet_active;
    // Finish an admitted packet if the lease closes, then drain locally.
    wire forward_packet = lease || packet_active;
    assign out_valid = packet_valid && forward_packet;
    assign packet_ready = forward_packet ? out_ready : 1'b1;
    always @(posedge bus_clk)
        if (bus_rst) packet_active <= 0;
        else if (out_valid) packet_active <= !(out_ready && out_last);
    capability_radio_window_to_c0 #(.LANES(8), .SAMPLES_PER_LANE(160), .SLOTS(73), .IQ_WORDS(376)) bridge (
        .radio_clk(fast_clk), .radio_reset(fast_rst), .bus_clk(bus_clk), .bus_reset(bus_rst),
        .radio_valid(event_valid), .radio_ready(event_ready), .radio_event(event_word),
        .result_error(), .window_error(), .bridge_error(), .window_release(),
        .c0_tdata(out_data), .c0_tvalid(packet_valid), .c0_tlast(out_last), .c0_tready(packet_ready)
    );
endmodule
