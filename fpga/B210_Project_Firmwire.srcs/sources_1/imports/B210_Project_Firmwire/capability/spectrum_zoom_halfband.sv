// SPDX-License-Identifier: LGPL-3.0-or-later
// A 55-tap, symmetric halfband stage. For continuous D2 service at
// four fast clocks per input, use two complex product lanes.
module capability_spectrum_zoom_halfband #(
    parameter WIDTH = 16,
    parameter LANES = 2,
    parameter SHIFT_TICKS = 0,
    parameter PIPELINED_OUTPUT = 0,
    parameter HISTORY_STYLE = "auto",
    parameter COEFF_FILE = "spectrum_zoom_halfband.mem"
)(
    input wire clk, reset,
    input wire sample_valid,
    input wire signed [WIDTH-1:0] sample_i, sample_q,
    input wire [63:0] sample_tick,
    output reg output_valid,
    output reg signed [WIDTH-1:0] output_i, output_q,
    output reg [63:0] output_tick,
    output reg overrun
);
    localparam ACC_WIDTH = WIDTH + 24;
    reg signed [17:0] coefficient [0:13];
    initial $readmemh(COEFF_FILE, coefficient);

    (* ram_style = HISTORY_STYLE *) reg signed [WIDTH-1:0] history_i [0:63], history_q [0:63];
    reg [5:0] head, job_head, filled;
    reg parity, issue_valid, address_valid, operands_valid, product_valid;
    reg address_first, operands_first, product_first;
    reg address_last, operands_last, product_last;
    reg [3:0] pair_index;
    reg signed [WIDTH+18:0] products_i [0:LANES-1], products_q [0:LANES-1];
    reg signed [ACC_WIDTH-1:0] acc_i, acc_q, sum_i, sum_q;
    reg signed [WIDTH-1:0] centre_i, centre_q;
    reg [63:0] job_tick, accumulate_tick;
    wire launch = sample_valid && filled >= 54 && !parity;
    wire [5:0] centre = head - 6'd27;

    if (SHIFT_TICKS) begin : short_tick_history
        // The centre tap is 27 accepted samples behind the new input.
        // A valid-gated fixed delay maps to SRLs without using block RAM.
        (* shreg_extract = "yes" *) reg [63:0] tick_delay [0:26];
        always @(posedge clk) if (!reset) begin
            if (sample_valid) begin
                tick_delay[0] <= sample_tick;
                for (int tap = 1; tap < 27; tap++)
                    tick_delay[tap] <= tick_delay[tap-1];
            end
            if (launch && !issue_valid) job_tick <= tick_delay[26];
        end
    end else begin : addressed_tick_history
        reg [63:0] history_tick [0:63];
        always @(posedge clk) if (!reset) begin
            if (sample_valid) history_tick[head] <= sample_tick;
            if (launch && !issue_valid) job_tick <= history_tick[centre];
        end
    end

    for (genvar lane = 0; lane < LANES; lane++) begin : multiply
        wire [3:0] pair = pair_index + 4'(lane);
        reg [5:0] near_addr, far_addr;
        reg [3:0] coefficient_addr;
        reg signed [WIDTH-1:0] near_i, far_i, near_q, far_q;
        reg signed [17:0] factor;
        wire signed [WIDTH:0] pair_i = near_i + far_i;
        wire signed [WIDTH:0] pair_q = near_q + far_q;
        always @(posedge clk) begin
            if (issue_valid) begin
                near_addr <= job_head - {1'b0, pair, 1'b0};
                far_addr <= job_head - (6'd54 - {1'b0, pair, 1'b0});
                coefficient_addr <= pair;
            end
            if (address_valid) begin
                near_i <= history_i[near_addr];
                far_i <= history_i[far_addr];
                near_q <= history_q[near_addr];
                far_q <= history_q[far_addr];
                factor <= coefficient[coefficient_addr];
            end
            if (operands_valid) begin
                products_i[lane] <= pair_i * factor;
                products_q[lane] <= pair_q * factor;
            end
        end
    end

    always @* begin
        sum_i = product_first ? ($signed(centre_i) * 65536) : acc_i;
        sum_q = product_first ? ($signed(centre_q) * 65536) : acc_q;
        for (int lane = 0; lane < LANES; lane++) begin
            sum_i = sum_i + products_i[lane];
            sum_q = sum_q + products_q[lane];
        end
    end

    function automatic signed [WIDTH-1:0] quantise(input signed [ACC_WIDTH-1:0] value);
        reg signed [ACC_WIDTH-1:0] rounded;
        begin
            rounded = (value + (value < 0 ? 65535 : 65536)) >>> 17;
            quantise = rounded[WIDTH-1:0];
        end
    endfunction

    if (PIPELINED_OUTPUT) begin : registered_sum_output
        reg final_valid;
        reg [63:0] final_tick;
        always @(posedge clk) begin
            if (reset) begin
                final_valid <= 0;
                output_valid <= 0;
            end else begin
                final_valid <= product_valid && product_last;
                if (product_valid && product_last) final_tick <= accumulate_tick;
                output_valid <= final_valid;
                if (final_valid) begin
                    output_i <= quantise(acc_i);
                    output_q <= quantise(acc_q);
                    output_tick <= final_tick;
                end
            end
        end
    end else begin : direct_sum_output
        always @(posedge clk) begin
            if (reset) output_valid <= 0;
            else begin
                output_valid <= product_valid && product_last;
                if (product_valid && product_last) begin
                    output_i <= quantise(sum_i);
                    output_q <= quantise(sum_q);
                    output_tick <= accumulate_tick;
                end
            end
        end
    end

    always @(posedge clk) begin
        if (reset) begin
            head <= 0;
            filled <= 0;
            parity <= 0;
            issue_valid <= 0;
            address_valid <= 0;
            operands_valid <= 0;
            product_valid <= 0;
            overrun <= 0;
        end else begin
            {address_valid, operands_valid, product_valid} <=
                {issue_valid, address_valid, operands_valid};
            {address_first, operands_first, product_first} <=
                {pair_index == 0, address_first, operands_first};
            {address_last, operands_last, product_last} <=
                {pair_index == 14 - LANES, address_last, operands_last};
            if (sample_valid) begin
                history_i[head] <= sample_i;
                history_q[head] <= sample_q;
                head <= head + 1'b1;
                parity <= !parity;
                if (filled < 54) filled <= filled + 1'b1;
            end
            if (issue_valid) begin
                issue_valid <= pair_index != 14 - LANES;
                pair_index <= pair_index + 4'(LANES);
            end
            if (product_valid) begin
                if (product_first) accumulate_tick <= job_tick;
                acc_i <= sum_i;
                acc_q <= sum_q;
            end
            if (launch) begin
                if (issue_valid) begin
                    overrun <= 1;
                end else begin
                    job_head <= head;
                    centre_i <= history_i[centre];
                    centre_q <= history_q[centre];
                    pair_index <= 0;
                    issue_valid <= 1;
                end
            end
        end
    end
endmodule
