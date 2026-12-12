// SPDX-License-Identifier: LGPL-3.0-or-later
// One shared fine-decimation FIR engine. The caller schedules one complete
// symmetric FIR job at a time and supplies pairs from the selected lane.
module capability_fine_fir_mac (
    input wire clk, reset,
    input wire valid,
    output wire ready,
    input wire first, last,
    input wire signed [15:0] a_i, a_q, b_i, b_q,
    input wire signed [17:0] coefficient,
    output reg result_valid,
    input wire result_ready,
    output reg signed [15:0] result_i, result_q
);
    wire signed [16:0] pair_i = $signed(a_i) + $signed(b_i);
    wire signed [16:0] pair_q = $signed(a_q) + $signed(b_q);
    reg signed [34:0] product_i, product_q;
    reg product_valid, product_first, product_last;
    reg signed [40:0] sum_i, sum_q;
    reg final_valid;
    reg signed [40:0] final_i, final_q;

    wire signed [40:0] term_i = {{6{product_i[34]}}, product_i};
    wire signed [40:0] term_q = {{6{product_q[34]}}, product_q};
    wire signed [40:0] next_i = product_first ? term_i : sum_i + term_i;
    wire signed [40:0] next_q = product_first ? term_q : sum_q + term_q;
    assign ready = !result_valid || result_ready;

    function signed [15:0] rounded(input signed [40:0] total);
        reg signed [40:0] value;
        begin
            value = (total + 41'sd65536) >>> 17;
            if (value > 41'sd32767)
                rounded = 16'sh7fff;
            else if (value < -41'sd32768)
                rounded = 16'sh8000;
            else
                rounded = value[15:0];
        end
    endfunction

    always @(posedge clk) begin
        if (reset) begin
            product_valid <= 0;
            result_valid <= 0;
            final_valid <= 0;
            sum_i <= 0;
            sum_q <= 0;
        end else if (ready) begin
            product_valid <= valid;
            if (valid) begin
                product_i <= pair_i * coefficient;
                product_q <= pair_q * coefficient;
                product_first <= first;
                product_last <= last;
            end
            final_valid <= product_valid && product_last;
            result_valid <= final_valid;
            if (final_valid) begin
                result_i <= rounded(final_i);
                result_q <= rounded(final_q);
            end
            if (product_valid) begin
                sum_i <= next_i;
                sum_q <= next_q;
                if (product_last) begin
                    final_i <= next_i;
                    final_q <= next_q;
                end
            end
        end
    end
endmodule
