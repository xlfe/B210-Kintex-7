// SPDX-License-Identifier: LGPL-3.0-or-later
// One or more equal-sized FIR banks and their aperture-ordered window source.
// After reset, accept one origin before starting the radio stream.
// The default keeps all lanes in the cohort. Lane config pulses are supplied
// by the producer on sample-free clocks at the chosen boundaries.
module capability_tuned_bank_windows #(
    parameter LANES = 2,
    parameter BANKS = 1,
    parameter DEPTH = 512,
    parameter TICK_BITS = 64,
    parameter REORDER_RAM_STYLE = "block",
    parameter MANAGED_COHORT = 0
)(
    input wire clk, reset,
    input wire start_valid,
    output wire start_ready,
    input wire [63:0] first_window_tick,
    input wire [LANES-1:0] configure,
    input wire [LANES-1:0] enabled_lanes, departure_armed,
    input wire [LANES-1:0][63:0] departure_cutoff,
    output wire [LANES-1:0] departure_drained,
    input wire change_valid,
    output wire change_ready, change_rejected,
    input wire [31:0] change_index,
    input wire [LANES-1:0] change_mask,
    input wire [LANES-1:0][2:0] rate_indices,
    input wire [LANES-1:0][31:0] phase_steps,
    input wire [LANES-1:0][3:0] profiles,
    input wire sample_valid,
    input wire signed [11:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire [LANES-1:0] coarse_overrun,
    output wire [LANES-1:0][31:0] dropped_total,
    output wire discarded,
    output wire event_valid,
    input wire event_ready,
    output wire [206:0] event_word
);
    localparam [31:0] COHORT = 32'hffffffff >> (32 - LANES);
    localparam [63:0] WINDOW_TICKS = 4480;
    localparam [63:0] HALF_RANGE = 64'd1 << (TICK_BITS - 1);
    wire reorder_ready, merged_valid, merged_ready, admitted_valid;
    reg started;
    reg [1:0] result_count;
    reg [204:0] result_slots [0:1];
    wire buffer_ready = result_count < 2;
    wire buffer_valid = result_count != 0;
    wire [1:0] result_occupied = {result_count == 2, buffer_valid};
    wire push_result = started && admitted_valid && buffer_ready;
    wire pop_result = started && buffer_valid && reorder_ready;
    wire [LANES-1:0] lane_enabled = MANAGED_COHORT ? enabled_lanes : {LANES{1'b1}};
    wire [LANES-1:0] lane_safe_valid;
    wire [LANES-1:0][63:0] lane_safe_tick;
    wire [31:0] window_cohort;
    wire [204:0] merged_record;
    wire window_ready;
    reg checks_valid, admission_valid, merge_covers_window;
    reg [1:0] slots_cover_window;
    reg [BANKS-1:0] bank_slots_cover_window;
    wire [BANKS-1:0] bank_slot_valid, bank_slot_ready;
    wire [BANKS-1:0][204:0] bank_slot_record;
    reg [LANES-1:0] registered_lane_checks;
    reg [63:0] window_tick, window_end_tick, window_half_tick;
    reg [LANES-1:0] previous_enabled;
    wire epoch_transition = (|configure) || lane_enabled != previous_enabled;
    wire window_valid = started && admission_valid && !epoch_transition;
    wire open_window = window_valid && window_ready;
    function automatic covers_window(input [63:0] bound, window_end);
        return $signed(bound - window_end) >= 0;
    endfunction

    assign start_ready = !reset && !started;

    always @(posedge clk) begin
        if (reset) begin
            started <= 0;
            window_tick <= 0;
            window_end_tick <= 0;
            window_half_tick <= 0;
        end else if (start_valid && start_ready) begin
            started <= 1;
            window_tick <= first_window_tick;
            window_end_tick <= first_window_tick + WINDOW_TICKS;
            window_half_tick <= first_window_tick + HALF_RANGE;
        end else if (open_window) begin
            window_tick <= window_tick + WINDOW_TICKS;
            window_end_tick <= window_end_tick + WINDOW_TICKS;
            window_half_tick <= window_half_tick + WINDOW_TICKS;
        end
    end

    // Keep the oldest result in slot zero. The reorder admission path
    // starts at a payload register without a head-select data mux.
    always @(posedge clk) begin
        if (reset) begin
            result_count <= 0;
        end else begin
            if (push_result) begin
                if (!buffer_valid || pop_result)
                    result_slots[0] <= merged_record;
                else
                    result_slots[1] <= merged_record;
            end else if (pop_result && result_occupied[1]) begin
                result_slots[0] <= result_slots[1];
            end
            if (push_result != pop_result)
                result_count <= push_result ? result_count + 1'b1 : result_count - 1'b1;
        end
    end

    localparam PER_BANK = LANES / BANKS;
    localparam BANK_LANE_BITS = PER_BANK > 1 ? $clog2(PER_BANK) : 1;
    wire [BANKS-1:0] active, bank_valid, bank_stale, bank_ready;
    wire [LANES-1:0] lanes_cover_window;

    // Each register proves one local bound for the same window end.
    // Reduce flags rather than comparing and forwarding 64-bit minima.
    // Invalidate both stages when a window opens or the lane epoch changes.
    always @(posedge clk) begin
        previous_enabled <= lane_enabled;
        if (reset || epoch_transition || open_window) begin
            checks_valid <= 0;
            admission_valid <= 0;
        end else begin
            checks_valid <= started && (|active);
            registered_lane_checks <= lanes_cover_window;
            merge_covers_window <= !merged_valid || covers_window(merged_record[199:136], window_end_tick);
            slots_cover_window[0] <= !result_occupied[0] || covers_window(result_slots[0][199:136], window_end_tick);
            slots_cover_window[1] <= !result_occupied[1] || covers_window(result_slots[1][199:136], window_end_tick);
            admission_valid <= checks_valid && (&registered_lane_checks) &&
                merge_covers_window && (&slots_cover_window) && (&bank_slots_cover_window);
        end
    end
    wire [BANKS-1:0][204:0] bank_record;

    for (genvar bank = 0; bank < BANKS; bank++) begin : groups
        localparam INDEX = bank;
        localparam BASE = INDEX * PER_BANK;
        assign active[INDEX] = |lane_enabled[BASE+:PER_BANK];
        wire [BANK_LANE_BITS-1:0] local_lane;
        wire [4:0] global_lane = 5'(local_lane) + 5'(BASE);
        wire [63:0] tick;
        wire [31:0] result_epoch, sequence_number, drops;
        wire [7:0] flags;
        wire signed [15:0] i_word, q_word;
        capability_tuned_fir_bank #(.LANES(PER_BANK), .LANE_BITS(BANK_LANE_BITS)) bank_core (
            .clk(clk), .reset(reset), .sample_valid(sample_valid && started),
            .sample_i(sample_i), .sample_q(sample_q), .sample_tick(sample_tick),
            .window_end_tick(window_end_tick), .lanes_cover_window(lanes_cover_window[BASE+:PER_BANK]),
            .lane_enabled(lane_enabled[BASE+:PER_BANK]), .configure(configure[BASE+:PER_BANK]),
            .rate_indices(rate_indices[BASE+:PER_BANK]), .phase_steps(phase_steps[BASE+:PER_BANK]),
            .profiles(profiles[BASE+:PER_BANK]), .coarse_overrun(coarse_overrun[BASE+:PER_BANK]),
            .dropped_total(dropped_total[BASE+:PER_BANK]), .safe_valid(), .safe_tick(), .lane_safe_valid(lane_safe_valid[BASE+:PER_BANK]),
            .lane_safe_tick(lane_safe_tick[BASE+:PER_BANK]),
            .result_valid(bank_valid[INDEX]),
            .result_ready(bank_ready[INDEX]), .result_stale(bank_stale[INDEX]),
            .result_lane(local_lane), .result_tick(tick), .result_epoch(result_epoch),
            .result_sequence(sequence_number), .result_dropped(drops), .result_flags(flags),
            .result_i(i_word), .result_q(q_word), .result_deadline()
        );
        assign bank_record[INDEX] = {global_lane, tick, sequence_number, result_epoch, drops, flags, i_word, q_word};
        always @(posedge clk)
            bank_slots_cover_window[INDEX] <= !bank_slot_valid[INDEX] ||
                covers_window(bank_slot_record[INDEX][199:136], window_end_tick);

        if (BANKS > 1) begin : local_slot
            reg occupied;
            reg [204:0] payload;
            // Only local occupancy controls acceptance into this slot.
            // A read returns credit on the following clock.
            assign bank_ready[INDEX] = started && (!occupied || bank_stale[INDEX]);
            assign bank_slot_valid[INDEX] = occupied;
            assign bank_slot_record[INDEX] = payload;
            always @(posedge clk) begin
                if (reset)
                    occupied <= 0;
                else if (occupied && bank_slot_ready[INDEX])
                    occupied <= 0;
                else if (bank_valid[INDEX] && bank_ready[INDEX] && !bank_stale[INDEX]) begin
                    occupied <= 1;
                    payload <= bank_record[INDEX];
                end
            end
        end else begin : no_slot
            assign bank_slot_valid[INDEX] = 0;
            assign bank_slot_record[INDEX] = 0;
        end
    end

    if (BANKS == 1) begin : single
        assign merged_valid = bank_valid[0] && !bank_stale[0];
        assign merged_record = bank_record[0];
        assign bank_ready[0] = started && (bank_stale[0] || merged_ready);
    end else begin : multiple
        capability_fir_bank_merge #(.BANKS(BANKS)) merge (
            .bank_valid(bank_slot_valid), .bank_record(bank_slot_record),
            .bank_stale({BANKS{1'b0}}), .bank_ready(bank_slot_ready),
            .result_valid(merged_valid),
            .result_ready(started && merged_ready), .result_payload(merged_record),
            .frontier_valid({BANKS{1'b0}}), .frontier({64*BANKS{1'b0}}),
            .safe_valid(), .safe_tick(), .*
        );
    end

    if (MANAGED_COHORT) begin : managed
        wire [LANES-1:0] mask, drained;
        wire discard_result, retain_result;
        reg held_discard;
        localparam LANE_BITS = LANES > 1 ? $clog2(LANES) : 1;
        wire [LANE_BITS-1:0] lane = merged_record[200+:LANE_BITS];
        wire [63:0] aperture = merged_record[199:136];
        assign window_cohort = 32'(mask);
        capability_window_cohort #(.LANES(LANES)) timeline (
            .advance(open_window), .window_mask(mask), .window_index(), .*
        );
        capability_lane_departure #(.LANES(LANES)) departure (
            .armed(departure_armed), .cutoff(departure_cutoff), .result_valid(merged_valid),
            .result_stale(1'b0), .result_lane(lane), .result_tick(aperture),
            .result_ready(discard_result), .output_valid(retain_result),
            .output_ready(1'b0), .*
        );
        // Discard decisions on held results return upstream credit on
        // the next clock. Preserve the decision if the cutoff disarms
        // while that result is still held.
        assign merged_ready = buffer_ready || held_discard;
        assign admitted_valid = retain_result && !held_discard;
        always @(posedge clk) begin
            if (reset || !merged_valid || merged_ready)
                held_discard <= 0;
            else if (discard_result)
                held_discard <= 1;
        end
        for (genvar n = 0; n < LANES; n++) begin : drain
            wire [BANKS-1:0] pending_bank_slot;
            for (genvar b = 0; b < BANKS; b++) begin : bank_pending
                assign pending_bank_slot[b] = bank_slot_valid[b] &&
                    bank_slot_record[b][204:200] == n &&
                    $signed(bank_slot_record[b][199:136] - departure_cutoff[n]) < 0;
            end
            // A merged record may outlive its bank's watermark.
            assign departure_drained[n] = drained[n] && !(|pending_bank_slot) &&
                !(merged_valid && lane == n && $signed(aperture - departure_cutoff[n]) < 0) &&
                !(result_occupied[0] && result_slots[0][204:200] == n) &&
                !(result_occupied[1] && result_slots[1][204:200] == n);
        end
    end else begin : fixed_cohort
        assign window_cohort = COHORT;
        assign admitted_valid = merged_valid;
        assign merged_ready = buffer_ready;
        assign departure_drained = 0;
        assign {change_ready, change_rejected} = 0;
    end

    capability_window_reorder #(
        .LANES(LANES), .DEPTH(DEPTH), .TICK_BITS(TICK_BITS), .RAM_STYLE(REORDER_RAM_STYLE),
        .PRECHECKED_SAFE(1), .PRECOMPUTED_HALF(1)
    ) reorder (
        .result_valid(started && buffer_valid), .result_ready(reorder_ready),
        .result_payload(result_slots[0]), .safe_tick(64'd0),
        .*
    );
endmodule
