// SPDX-License-Identifier: LGPL-3.0-or-later
// Stage rate, filter and tuning writes, then queue a lane-local update.
// Apply pending updates on a sample-free clock before the boundary sample.
module capability_lane_user_settings #(
    parameter LANES = 2,
    parameter [3*LANES-1:0] RATE_CEILINGS = 0,
    parameter [2:0] SLOWEST_RATE_INDEX = 7,
    parameter CONFIGURE_INITIAL = 0
)(
    input wire clk, reset,
    input wire start,
    input wire [63:0] first_window_tick,
    input wire sample_valid,
    input wire [63:0] sample_tick,
    input wire write,
    input wire [7:0] address,
    input wire [31:0] data,
    output wire [LANES-1:0] configure,
    output reg [LANES-1:0][2:0] rate_indices,
    output reg [LANES-1:0][31:0] phase_steps,
    output reg [LANES-1:0][3:0] profiles,
    output reg [LANES-1:0] pending,
    output reg rejected,
    output wire [63:0] bank_status, lane_status, lane_phase_status
);
    localparam [63:0] WINDOW_TICKS = 4480;
    localparam [7:0] PHASE_ADDRESS = 61, PROFILE_ADDRESS = 62, COMMIT_ADDRESS = 63, SELECT_ADDRESS = 64;
    reg active, boundary_due, staged_valid;
    reg [4:0] selected_lane;
    reg [LANES-1:0][31:0] active_epochs, applied_phases;
    reg [LANES-1:0][2:0] applied_rates;
    reg [LANES-1:0][3:0] applied_profiles;
    assign bank_status = {24'h43324c, 1'b0, 6'(LANES), rejected, 32'(pending)};
    assign lane_status = {20'd0, selected_lane, applied_profiles[selected_lane],
                          applied_rates[selected_lane], active_epochs[selected_lane]};
    assign lane_phase_status = {27'd0, selected_lane, applied_phases[selected_lane]};
    reg [63:0] next_boundary;
    reg [31:0] staged_phase;
    reg [3:0] staged_profile;
    reg [2:0] staged_rate;
    wire [4:0] target = data[4:0];
    wire apply = !reset && boundary_due && !sample_valid;
    assign configure = apply ? pending : {LANES{1'b0}};

    always @(posedge clk) begin
        if (reset) begin
            active <= 0;
            boundary_due <= 0;
            next_boundary <= 0;
            staged_phase <= 0;
            staged_profile <= 0;
            staged_rate <= 0;
            staged_valid <= 1;
            pending <= CONFIGURE_INITIAL ? {LANES{1'b1}} : {LANES{1'b0}};
            rate_indices <= RATE_CEILINGS;
            phase_steps <= 0;
            profiles <= 0;
            rejected <= 0;
            selected_lane <= 0;
            active_epochs <= 0;
            applied_phases <= 0;
            applied_rates <= 0;
            applied_profiles <= 0;
        end else begin
            if (start) begin
                active <= 1;
                boundary_due <= 1;
                next_boundary <= first_window_tick + WINDOW_TICKS;
            end else if (active && sample_valid && sample_tick + 64'd1 == next_boundary) begin
                boundary_due <= 1;
                next_boundary <= next_boundary + WINDOW_TICKS;
            end else if (apply) begin
                boundary_due <= 0;
            end
            if (apply) begin
                pending <= 0;
                for (int lane = 0; lane < LANES; lane++)
                    if (pending[lane]) begin
                        active_epochs[lane] <= active_epochs[lane] + 1'b1;
                        applied_phases[lane] <= phase_steps[lane];
                        applied_rates[lane] <= rate_indices[lane];
                        applied_profiles[lane] <= profiles[lane];
                    end
            end

            if (write) case (address)
                PHASE_ADDRESS: staged_phase <= data;
                PROFILE_ADDRESS: if (data[31:7] == 0 && data[6:3] < 2) begin
                    staged_rate <= data[2:0];
                    staged_profile <= data[6:3];
                    staged_valid <= 1;
                end else begin
                    staged_valid <= 0;
                    rejected <= 1;
                end
                COMMIT_ADDRESS: if (data == 32'h80000000)
                    rejected <= 0;
                else if (staged_valid && data[31:5] == 0 && target < LANES &&
                         staged_rate >= RATE_CEILINGS[3*target+:3] &&
                         staged_rate <= SLOWEST_RATE_INDEX && (!pending[target] || apply)) begin
                    pending[target] <= 1;
                    phase_steps[target] <= staged_phase;
                    rate_indices[target] <= staged_rate;
                    profiles[target] <= staged_profile;
                end else rejected <= 1;
                SELECT_ADDRESS: if (data[31:5] == 0 && target < LANES)
                    selected_lane <= target;
                else rejected <= 1;
                default: ;
            endcase
        end
    end
endmodule
