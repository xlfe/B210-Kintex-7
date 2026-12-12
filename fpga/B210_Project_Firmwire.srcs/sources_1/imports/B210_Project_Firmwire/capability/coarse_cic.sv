// SPDX-License-Identifier: LGPL-3.0-or-later
// One complex lane. Valid samples must have contiguous aperture ticks.
// Reset the lane on retune or input discontinuity. RATE=0 selects
// rate_35 dynamically. A changed rate resets this lane and discards
// any sample presented on the configuration edge.
module capability_coarse_cic #(
    parameter RATE = 7
)(
    input wire clk, reset, sample_valid, rate_35,
    input wire signed [15:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output wire output_valid,
    output wire signed [15:0] output_i, output_q,
    output wire [63:0] output_tick
);
    localparam ORDER = 5;
    localparam GAIN_7 = 7 ** ORDER, GAIN_35 = 35 ** ORDER;
    localparam SUPPORT_7 = ORDER * 6, SUPPORT_35 = ORDER * 34;
    localparam MAX_RATE = RATE == 0 ? 35 : RATE;
    localparam WIDTH = 16 + $clog2(MAX_RATE ** ORDER);
    localparam COUNT_BITS = $clog2(MAX_RATE);
    localparam WARM_BITS = $clog2(ORDER * (MAX_RATE - 1) + 1);

    wire select_35, lane_reset;
    if (RATE == 0) begin : dynamic_rate
        reg active_rate_35;
        always @(posedge clk) active_rate_35 <= rate_35;
        assign select_35 = active_rate_35;
        assign lane_reset = reset || rate_35 != active_rate_35;
    end else begin : fixed_rate
        assign select_35 = RATE == 35;
        assign lane_reset = reset;
    end
    wire [COUNT_BITS-1:0] last_phase = select_35 ? COUNT_BITS'(34) : COUNT_BITS'(6);
    wire [WARM_BITS-1:0] support = select_35 ? WARM_BITS'(SUPPORT_35) : WARM_BITS'(SUPPORT_7);
    wire [WIDTH-1:0] half_gain = select_35 ? WIDTH'(GAIN_35 / 2) : WIDTH'(GAIN_7 / 2);

    wire [ORDER:0] integrator_valid, comb_valid;
    wire [63:0] integrator_tick [0:ORDER], comb_tick [0:ORDER];
    wire [WIDTH-1:0] integrator_i [0:ORDER], integrator_q [0:ORDER];
    wire [WIDTH-1:0] comb_i [0:ORDER], comb_q [0:ORDER];
    reg [COUNT_BITS-1:0] phase;
    reg [WARM_BITS-1:0] warm;
    reg [ORDER-1:0] full_support;

    assign integrator_valid[0] = sample_valid;
    assign integrator_tick[0] = sample_tick;
    assign integrator_i[0] = {{(WIDTH-16){sample_i[15]}}, sample_i};
    assign integrator_q[0] = {{(WIDTH-16){sample_q[15]}}, sample_q};
    assign comb_valid[0] = integrator_valid[ORDER] && phase == last_phase;
    assign comb_tick[0] = integrator_tick[ORDER];
    assign comb_i[0] = integrator_i[ORDER];
    assign comb_q[0] = integrator_q[ORDER];

    // Comb state must advance during warm-up. Carry the support bit
    // separately so the first published output has a complete aperture.
    reg [ORDER-1:0] publish;
    always @(posedge clk) begin
        if (lane_reset) begin
            phase <= 0;
            warm <= 0;
            full_support <= 0;
            publish <= 0;
        end else begin
            if (sample_valid && warm < support)
                warm <= warm + 1'b1;
            full_support <= {full_support[ORDER-2:0], warm == support};
            if (integrator_valid[ORDER])
                phase <= phase == last_phase ? 0 : phase + 1'b1;
            publish <= {publish[ORDER-2:0], comb_valid[0] && full_support[ORDER-1]};
        end
    end

    for (genvar stage = 0; stage < ORDER; stage++) begin : stages
        reg integrated, differentiated;
        reg [63:0] input_tick, difference_tick;
        reg [WIDTH-1:0] accum_i, accum_q, previous_i, previous_q, delta_i, delta_q;

        always @(posedge clk) begin
            if (lane_reset) begin
                integrated <= 0;
                differentiated <= 0;
                accum_i <= 0;
                accum_q <= 0;
                previous_i <= 0;
                previous_q <= 0;
            end else begin
                integrated <= integrator_valid[stage];
                differentiated <= comb_valid[stage];
                if (integrator_valid[stage]) begin
                    accum_i <= accum_i + integrator_i[stage];
                    accum_q <= accum_q + integrator_q[stage];
                    input_tick <= integrator_tick[stage];
                end
                if (comb_valid[stage]) begin
                    previous_i <= comb_i[stage];
                    previous_q <= comb_q[stage];
                    delta_i <= comb_i[stage] - previous_i;
                    delta_q <= comb_q[stage] - previous_q;
                    difference_tick <= comb_tick[stage];
                end
            end
        end

        assign integrator_valid[stage+1] = integrated;
        assign integrator_i[stage+1] = accum_i;
        assign integrator_q[stage+1] = accum_q;
        assign integrator_tick[stage+1] = input_tick;
        assign comb_valid[stage+1] = differentiated;
        assign comb_i[stage+1] = delta_i;
        assign comb_q[stage+1] = delta_q;
        assign comb_tick[stage+1] = difference_tick;
    end

    // Each stage decides one quotient bit against a constant divisor.
    // This preserves exact rounding without a long combinational divide.
    wire [16:0] scale_valid;
    wire [63:0] scale_tick [0:16];
    wire [WIDTH-1:0] remainder_i [0:16], remainder_q [0:16];
    wire [15:0] quotient_i [0:16], quotient_q [0:16];
    wire [16:0] negative_i, negative_q;
    assign scale_valid[0] = comb_valid[ORDER] && publish[ORDER-1];
    assign scale_tick[0] = comb_tick[ORDER] - (select_35 ? 64'd85 : 64'd15);
    assign negative_i[0] = comb_i[ORDER][WIDTH-1];
    assign negative_q[0] = comb_q[ORDER][WIDTH-1];
    assign remainder_i[0] = (negative_i[0] ? -comb_i[ORDER] : comb_i[ORDER]) + half_gain;
    assign remainder_q[0] = (negative_q[0] ? -comb_q[ORDER] : comb_q[ORDER]) + half_gain;
    assign quotient_i[0] = 0;
    assign quotient_q[0] = 0;

    for (genvar stage = 0; stage < 16; stage++) begin : scale
        wire [WIDTH-1:0] divisor = select_35
            ? WIDTH'(GAIN_35) << (15 - stage)
            : WIDTH'(GAIN_7) << (15 - stage);
        reg valid, sign_i, sign_q;
        reg [63:0] tick;
        reg [WIDTH-1:0] residue_i, residue_q;
        reg [15:0] bits_i, bits_q;
        wire fits_i = remainder_i[stage] >= divisor;
        wire fits_q = remainder_q[stage] >= divisor;
        always @(posedge clk) begin
            valid <= !lane_reset && scale_valid[stage];
            if (scale_valid[stage]) begin
                residue_i <= fits_i ? remainder_i[stage] - divisor : remainder_i[stage];
                residue_q <= fits_q ? remainder_q[stage] - divisor : remainder_q[stage];
                bits_i <= {quotient_i[stage][14:0], fits_i};
                bits_q <= {quotient_q[stage][14:0], fits_q};
                sign_i <= negative_i[stage];
                sign_q <= negative_q[stage];
                tick <= scale_tick[stage];
            end
        end
        assign scale_valid[stage+1] = valid;
        assign scale_tick[stage+1] = tick;
        assign remainder_i[stage+1] = residue_i;
        assign remainder_q[stage+1] = residue_q;
        assign quotient_i[stage+1] = bits_i;
        assign quotient_q[stage+1] = bits_q;
        assign negative_i[stage+1] = sign_i;
        assign negative_q[stage+1] = sign_q;
    end

    assign output_valid = !lane_reset && scale_valid[16];
    assign output_i = negative_i[16] ? -quotient_i[16] : quotient_i[16];
    assign output_q = negative_q[16] ? -quotient_q[16] : quotient_q[16];
    assign output_tick = scale_tick[16];
endmodule
