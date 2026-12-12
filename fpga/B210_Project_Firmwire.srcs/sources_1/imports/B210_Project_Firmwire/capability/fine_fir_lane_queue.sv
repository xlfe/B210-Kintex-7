// SPDX-License-Identifier: LGPL-3.0-or-later
// One queue head per lane. The dispatcher can reserve a head while
// busy, so a retune never overwrites it. The engine checks its epoch.
module capability_fine_fir_lane_queue (
    input wire clk, reset, configure,
    input wire [15:0] coarse_decimation,
    input wire [3:0] profile,
    input wire [31:0] epoch, cycle,
    input wire sample_valid,
    input wire [63:0] sample_tick,
    input wire [31:0] history_sequence,
    input wire take,
    output reg pending,
    output reg [31:0] deadline, anchor, job_epoch, sequence_number, drops,
    output reg [3:0] job_profile,
    output reg [63:0] tick,
    output reg [31:0] dropped_total,
    output reg frontier_valid,
    output reg [63:0] frontier_tick
);
    reg [5:0] filled;
    reg odd;
    reg [31:0] next_sequence;
    wire release_job = !configure && sample_valid && filled == 62 && !odd;
    wire room = !pending || take;

    // This lane produces one result every two coarse samples. The
    // clock domain runs four times faster than the radio timebase.
    wire [31:0] period = {13'd0, coarse_decimation, 3'b0};
    wire [63:0] aperture_delay = (64'(coarse_decimation) << 5) - 64'(coarse_decimation);

    always @(posedge clk) begin
        if (reset) begin
            frontier_valid <= 0;
            pending <= 0;
            filled <= 0;
            odd <= 0;
            next_sequence <= 0;
            dropped_total <= 0;
        end else begin
            if (take) pending <= 0;
            if (configure) begin
                frontier_valid <= 0;
                filled <= 0;
                odd <= 0;
                next_sequence <= 0;
                dropped_total <= 0;
            end else if (sample_valid) begin
                if (filled == 0) begin
                    // The first complete FIR has its centre 31 samples
                    // after this input. Earlier windows can drain while
                    // the remainder of the history warms up.
                    frontier_valid <= 1;
                    frontier_tick <= sample_tick + aperture_delay;
                end
                if (filled != 62) filled <= filled + 1'b1;
                odd <= !odd;
                if (release_job) begin
                    // Later jobs have apertures at least two coarse
                    // samples beyond the job released on this edge.
                    frontier_valid <= 1;
                    frontier_tick <= sample_tick - aperture_delay
                        + (64'(coarse_decimation) << 1);
                    next_sequence <= next_sequence + 1'b1;
                    if (room) begin
                        pending <= 1;
                        deadline <= cycle + period;
                        anchor <= history_sequence;
                        job_epoch <= epoch;
                        job_profile <= profile;
                        tick <= sample_tick - aperture_delay;
                        sequence_number <= next_sequence;
                        drops <= dropped_total;
                    end else begin
                        dropped_total <= dropped_total + 1'b1;
                    end
                end
            end
        end
    end
endmodule
