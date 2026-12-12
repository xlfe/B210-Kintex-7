// SPDX-License-Identifier: LGPL-3.0-or-later
// A group of tuned lanes feeding one shared fine FIR engine. Assign
// lane rates to a bank so its dispatcher can meet the output deadlines.
module capability_tuned_fir_bank #(
    parameter LANES = 2,
    parameter LANE_BITS = LANES > 1 ? $clog2(LANES) : 1,
    parameter NCO_FILE = "spectrum_zoom_nco.mem",
    parameter HALFBAND_FILE = "spectrum_zoom_halfband.mem",
    parameter FINE_FILE = "fine_fir_profiles.mem"
)(
    input wire clk, reset,
    input wire [LANES-1:0] configure, lane_enabled,
    input wire [LANES-1:0][2:0] rate_indices,
    input wire [LANES-1:0][31:0] phase_steps,
    input wire [LANES-1:0][3:0] profiles,
    input wire sample_valid,
    input wire signed [11:0] sample_i, sample_q,
    input wire [63:0] sample_tick, window_end_tick,
    output wire [LANES-1:0] coarse_overrun,
    output wire [LANES-1:0][31:0] dropped_total,
    output wire safe_valid,
    output wire [63:0] safe_tick,
    output wire [LANES-1:0] lane_safe_valid,
    output wire [LANES-1:0][63:0] lane_safe_tick,
    output wire [LANES-1:0] lanes_cover_window,
    output wire result_valid,
    input wire result_ready,
    output wire result_stale,
    output wire [LANE_BITS-1:0] result_lane,
    output wire [31:0] result_epoch, result_deadline, result_sequence, result_dropped,
    output wire [7:0] result_flags,
    output wire [63:0] result_tick,
    output wire signed [15:0] result_i, result_q
);
    wire [LANES-1:0][31:0] live_epochs;
    wire [LANES-1:0][15:0] coarse_decimations;
    wire [LANES-1:0][3:0] lane_profiles;
    reg [LANES-1:0] pending, ingress_overrun;
    wire [LANES-1:0] filter_overrun;
    reg [31:0] saved_iq [0:LANES-1];
    reg [63:0] saved_tick [0:LANES-1];
    reg write_valid;
    reg [LANE_BITS-1:0] write_lane;

    // The history port accepts a write every clock, even while a FIR
    // output stalls. Each nonempty lane is serviced within LANES clocks
    // if coarse arrivals are spaced at least LANES clocks apart.
    always @* begin
        write_valid = 0;
        write_lane = 0;
        for (int lane = LANES - 1; lane >= 0; lane--)
            if (pending[lane] && lane_enabled[lane] && !configure[lane]) begin
                write_valid = 1;
                write_lane = LANE_BITS'(lane);
            end
    end

    function automatic [15:0] coarse_rate(input [2:0] index);
        case (index)
            0: coarse_rate = 14;
            1: coarse_rate = 28;
            2: coarse_rate = 56;
            3: coarse_rate = 112;
            4: coarse_rate = 140;
            5: coarse_rate = 280;
            6: coarse_rate = 560;
            7: coarse_rate = 1120;
        endcase
    endfunction

    for (genvar lane = 0; lane < LANES; lane++) begin : lanes
        localparam INDEX = lane;
        wire valid;
        wire signed [15:0] i_word, q_word;
        wire [63:0] tick;
        wire feed = sample_valid && lane_enabled[INDEX];
        wire dequeue = write_valid && write_lane == INDEX;
        reg [15:0] decimation;
        reg [3:0] profile;
        capability_tuned_coarse_lane #(.NCO_FILE(NCO_FILE), .HALFBAND_FILE(HALFBAND_FILE)) coarse (
            .clk(clk), .reset(reset), .configure(configure[INDEX]),
            .rate_index(rate_indices[INDEX]), .phase_step(phase_steps[INDEX]),
            .sample_valid(feed), .sample_i(sample_i), .sample_q(sample_q),
            .sample_tick(sample_tick), .output_valid(valid), .output_i(i_word),
            .output_q(q_word), .output_tick(tick), .epoch(live_epochs[INDEX]),
            .overrun(filter_overrun[INDEX])
        );
        assign coarse_decimations[INDEX] = decimation;
        assign lane_profiles[INDEX] = profile;

        always @(posedge clk) begin
            if (reset || configure[INDEX]) begin
                pending[INDEX] <= 0;
                ingress_overrun[INDEX] <= 0;
                decimation <= reset ? 16'd14 : coarse_rate(rate_indices[INDEX]);
                profile <= reset ? 4'd0 : profiles[INDEX];
            end else begin
                if (dequeue) pending[INDEX] <= 0;
                if (valid && (!pending[INDEX] || dequeue)) begin
                    pending[INDEX] <= 1;
                    saved_iq[INDEX] <= {i_word, q_word};
                    saved_tick[INDEX] <= tick;
                end else if (valid) begin
                    ingress_overrun[INDEX] <= 1;
                end
            end
        end
    end

    assign coarse_overrun = ingress_overrun | filter_overrun;
    capability_fine_fir_bank #(.LANES(LANES), .LANE_BITS(LANE_BITS), .ROM_FILE(FINE_FILE)) fine (
        .sample_valid(write_valid), .sample_lane(write_lane),
        .sample_iq(saved_iq[write_lane]), .sample_tick(saved_tick[write_lane]), .*
    );
endmodule
