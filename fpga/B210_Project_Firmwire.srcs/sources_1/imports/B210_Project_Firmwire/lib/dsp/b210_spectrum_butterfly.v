// SPDX-License-Identifier: LGPL-3.0-or-later
// One radix-2 DIT butterfly per cycle. Data are signed 19-bit codes;
// weights are signed Q16 with an explicit sign and unity bit.
module b210_spectrum_butterfly (
    input wire clk, reset, in_valid,
    input wire signed [18:0] a_i, a_q, b_i, b_q,
    input wire signed [17:0] w_i, w_q,
    output reg out_valid, overflow,
    output reg signed [18:0] sum_i, sum_q, diff_i, diff_q
);
    reg valid_product, valid_add;
    reg signed [36:0] ii, qq, iq, qi;
    reg signed [34:0] scaled_i, scaled_q;
    reg signed [38:0] wide_sum_i, wide_sum_q, wide_diff_i, wide_diff_q;

    wire signed [38:0] product_i = $signed({{2{ii[36]}}, ii}) - $signed({{2{qq[36]}}, qq});
    wire signed [38:0] product_q = $signed({{2{iq[36]}}, iq}) + $signed({{2{qi[36]}}, qi});
    wire signed [38:0] left_i = {{4{scaled_i[34]}}, scaled_i};
    wire signed [38:0] left_q = {{4{scaled_q[34]}}, scaled_q};

    function [19:0] round_clip(input signed [38:0] code);
        reg signed [38:0] floor_code, rounded;
        begin
            floor_code = code >>> 17;
            rounded = floor_code + $signed({38'd0, code[16] &&
                                               ((|code[15:0]) || floor_code[0])});
            if (rounded > 39'sd262143)
                round_clip = {1'b1, 19'h3ffff};
            else if (rounded < -39'sd262144)
                round_clip = {1'b1, 19'h40000};
            else
                round_clip = {1'b0, rounded[18:0]};
        end
    endfunction

    wire [19:0] si = round_clip(wide_sum_i);
    wire [19:0] sq = round_clip(wide_sum_q);
    wire [19:0] di = round_clip(wide_diff_i);
    wire [19:0] dq = round_clip(wide_diff_q);

    always @(posedge clk) begin
        if (reset) begin
            valid_product <= 0;
            valid_add <= 0;
            out_valid <= 0;
            overflow <= 0;
        end else begin
            valid_product <= in_valid;
            valid_add <= valid_product;
            out_valid <= valid_add;
            if (in_valid) begin
                ii <= b_i * w_i;
                qq <= b_q * w_q;
                iq <= b_i * w_q;
                qi <= b_q * w_i;
                scaled_i <= {a_i, 16'd0};
                scaled_q <= {a_q, 16'd0};
            end
            if (valid_product) begin
                wide_sum_i <= left_i + product_i;
                wide_sum_q <= left_q + product_q;
                wide_diff_i <= left_i - product_i;
                wide_diff_q <= left_q - product_q;
            end
            if (valid_add) begin
                sum_i <= si[18:0];
                sum_q <= sq[18:0];
                diff_i <= di[18:0];
                diff_q <= dq[18:0];
            end
            overflow <= valid_add && (si[19] || sq[19] || di[19] || dq[19]);
        end
    end
endmodule
