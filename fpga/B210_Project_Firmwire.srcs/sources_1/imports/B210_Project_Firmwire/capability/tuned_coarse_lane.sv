// SPDX-License-Identifier: LGPL-3.0-or-later
// Configuration takes effect at the supplied boundary, before its first
// sample. The caller chooses a boundary and leaves that clock sample-free.
module capability_tuned_coarse_lane #(
    parameter NCO_FILE = "spectrum_zoom_nco.mem",
    parameter HALFBAND_FILE = "spectrum_zoom_halfband.mem"
)(
    input wire clk, reset, configure,
    input wire [2:0] rate_index,
    input wire [31:0] phase_step,
    input wire sample_valid,
    input wire signed [11:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire output_valid,
    output wire signed [15:0] output_i, output_q,
    output wire [63:0] output_tick,
    output reg [31:0] epoch,
    output wire overrun
);
    reg [2:0] active_rate;
    reg [31:0] active_step;
    wire clear_lane = reset || configure;
    wire mixed_valid, coarse_valid;
    wire signed [12:0] mixed_i, mixed_q;
    wire [63:0] mixed_tick;
    wire signed [15:0] scaled_i = {mixed_i, 3'b0};
    wire signed [15:0] scaled_q = {mixed_q, 3'b0};

    always @(posedge clk) begin
        if (reset) begin
            active_rate <= 0;
            active_step <= 0;
            epoch <= 0;
        end else if (configure) begin
            active_rate <= rate_index;
            active_step <= phase_step;
            epoch <= epoch + 1'b1;
        end
    end

    capability_spectrum_zoom_mixer #(.ROM_FILE(NCO_FILE)) mixer (
        .clk(clk), .reset(clear_lane), .phase_step(active_step),
        .sample_valid(sample_valid), .sample_i(sample_i), .sample_q(sample_q),
        .sample_tick(sample_tick), .output_valid(mixed_valid),
        .output_i(mixed_i), .output_q(mixed_q), .output_tick(mixed_tick)
    );
    capability_coarse_lane #(.COEFF_FILE(HALFBAND_FILE)) coarse (
        .clk(clk), .reset(clear_lane), .rate_index(active_rate),
        .sample_valid(mixed_valid), .sample_i(scaled_i), .sample_q(scaled_q),
        .sample_tick(mixed_tick), .output_valid(coarse_valid),
        .output_i(output_i), .output_q(output_q), .output_tick(output_tick), .overrun(overrun)
    );
    assign output_valid = !clear_lane && coarse_valid;
endmodule
