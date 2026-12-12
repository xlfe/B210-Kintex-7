// SPDX-License-Identifier: LGPL-3.0-or-later
// Supply fast_clk at four times radio_clk or faster. All decimations
// stay warm. Select the output in the radio domain on a frame boundary.
module capability_spectrum_zoom_frontend #(
    parameter NCO_FILE = "spectrum_zoom_nco.mem",
    parameter COEFF_FILE = "spectrum_zoom_halfband.mem"
)(
    input wire radio_clk, radio_reset, fast_clk, fast_reset,
    input wire [1:0] zoom,
    input wire [31:0] phase_step,
    input wire sample_valid,
    input wire signed [11:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire output_valid,
    output wire signed [15:0] output_i, output_q,
    output wire [63:0] output_tick,
    output reg input_overflow,
    output reg fast_overflow
);
    wire mixed_valid;
    wire signed [12:0] mixed_i, mixed_q;
    wire [63:0] mixed_tick;
    capability_spectrum_zoom_mixer #(.ROM_FILE(NCO_FILE)) mixer (
        .clk(radio_clk), .reset(radio_reset), .sample_valid(sample_valid),
        .output_valid(mixed_valid), .output_i(mixed_i), .output_q(mixed_q),
        .output_tick(mixed_tick), .*
    );

    wire mixed_ready, fast_valid;
    wire [89:0] fast_sample;
    reg [1:0] cooldown;
    wire issue = fast_valid && cooldown == 0;
    capability_window_event_cdc #(.EVENT_WIDTH(90)) ingress (
        .reset(radio_reset), .bus_reset(fast_reset),
        .radio_clk(radio_clk), .bus_clk(fast_clk),
        .radio_valid(mixed_valid), .radio_ready(mixed_ready),
        .radio_event({mixed_tick, mixed_i, mixed_q}),
        .bus_valid(fast_valid), .bus_ready(cooldown == 0), .bus_event(fast_sample)
    );

    wire [2:0] valid, overrun;
    wire [2:0][15:0] i_word, q_word;
    wire [2:0][63:0] tick;
    capability_spectrum_zoom_cascade #(.COEFF_FILE(COEFF_FILE)) cascade (
        .clk(fast_clk), .reset(fast_reset), .sample_valid(issue),
        .sample_i({{3{fast_sample[25]}}, fast_sample[25:13]}),
        .sample_q({{3{fast_sample[12]}}, fast_sample[12:0]}),
        .sample_tick(fast_sample[89:26]), .output_valid(valid),
        .output_i(i_word), .output_q(q_word), .output_tick(tick), .overrun(overrun)
    );

    // One FIFO entry can carry simultaneous outputs from any two or
    // three stages. The sum of their rates is 7/8 of the radio rate.
    wire result_valid = |valid;
    wire result_ready, radio_valid;
    wire [290:0] radio_sample;
    capability_window_event_cdc #(.EVENT_WIDTH(291)) egress (
        .reset(fast_reset), .bus_reset(radio_reset),
        .radio_clk(fast_clk), .bus_clk(radio_clk),
        .radio_valid(result_valid), .radio_ready(result_ready),
        .radio_event({valid, tick, i_word, q_word}),
        .bus_valid(radio_valid), .bus_ready(1'b1), .bus_event(radio_sample)
    );

    wire [2:0] radio_bands;
    wire [2:0][63:0] radio_ticks;
    wire [2:0][15:0] radio_i, radio_q;
    assign {radio_bands, radio_ticks, radio_i, radio_q} = radio_sample;
    wire [1:0] band = zoom - 1'b1;
    assign output_valid = !radio_reset &&
        (zoom == 0 ? sample_valid : radio_valid && radio_bands[band]);
    assign {output_tick, output_i, output_q} = zoom == 0 ?
        {sample_tick, {4{sample_i[11]}}, sample_i, {4{sample_q[11]}}, sample_q} :
        {radio_ticks[band], radio_i[band], radio_q[band]};

    always @(posedge radio_clk)
        if (radio_reset)
            input_overflow <= 0;
        else if (mixed_valid && !mixed_ready)
            input_overflow <= 1;

    always @(posedge fast_clk) begin
        if (fast_reset) begin
            cooldown <= 0;
            fast_overflow <= 0;
        end else begin
            if (issue)
                cooldown <= 3;
            else if (cooldown != 0)
                cooldown <= cooldown - 1'b1;
            if ((result_valid && !result_ready) || |overrun)
                fast_overflow <= 1;
        end
    end
endmodule
