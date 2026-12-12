// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_wideband_fir (
    input wire clk, reset, in_valid,
    input wire signed [23:0] input_code,
    output wire out_valid,
    output reg signed [23:0] output_code
);
    reg signed [23:0] history [0:31];
    reg signed [24:0] folded [0:15];
    reg signed [23:0] centre;
    reg signed [39:0] products [0:16];
    reg signed [39:0] sum_8 [0:7];
    reg signed [39:0] sum_4 [0:3];
    reg signed [39:0] sum_2 [0:1];
    reg signed [39:0] centre_8, centre_4, centre_2, accumulator;
    reg [6:0] valid_pipe;
    integer n;

    function signed [15:0] coefficient(input integer tap);
        case (tap)
            0: coefficient = 16'sd194;
            1: coefficient = -16'sd154;
            2: coefficient = 16'sd183;
            3: coefficient = -16'sd183;
            4: coefficient = 16'sd142;
            5: coefficient = -16'sd44;
            6: coefficient = -16'sd118;
            7: coefficient = 16'sd350;
            8: coefficient = -16'sd649;
            9: coefficient = 16'sd1003;
            10: coefficient = -16'sd1394;
            11: coefficient = 16'sd1797;
            12: coefficient = -16'sd2184;
            13: coefficient = 16'sd2525;
            14: coefficient = -16'sd2792;
            15: coefficient = 16'sd2962;
            default: coefficient = 16'sd29492;
        endcase
    endfunction

    wire signed [39:0] floor_code = accumulator >>> 15;
    wire increment = accumulator[14] && (|accumulator[13:0] || floor_code[0]);
    wire signed [39:0] rounded = floor_code + $signed({39'd0, increment});
    assign out_valid = valid_pipe[6];

    always @(posedge clk)
        if (reset) begin
            valid_pipe <= 0;
            output_code <= 0;
            for (n = 0; n < 32; n = n + 1)
                history[n] <= 0;
        end else begin
            valid_pipe <= {valid_pipe[5:0], in_valid};
            if (in_valid) begin
                history[0] <= input_code;
                for (n = 1; n < 32; n = n + 1)
                    history[n] <= history[n-1];
                folded[0] <= input_code + history[31];
                for (n = 1; n < 16; n = n + 1)
                    folded[n] <= history[n-1] + history[31-n];
                centre <= history[15];
            end
            for (n = 0; n < 16; n = n + 1)
                products[n] <= folded[n] * coefficient(n);
            products[16] <= centre * coefficient(16);
            for (n = 0; n < 8; n = n + 1)
                sum_8[n] <= products[2*n] + products[2*n+1];
            centre_8 <= products[16];
            for (n = 0; n < 4; n = n + 1)
                sum_4[n] <= sum_8[2*n] + sum_8[2*n+1];
            centre_4 <= centre_8;
            for (n = 0; n < 2; n = n + 1)
                sum_2[n] <= sum_4[2*n] + sum_4[2*n+1];
            centre_2 <= centre_4;
            accumulator <= sum_2[0] + sum_2[1] + centre_2;
            // The output register and final valid step follow accumulation.
            output_code <= rounded > 40'sd8388607 ? 24'sh7fffff :
                           rounded < -40'sd8388608 ? 24'sh800000 : rounded[23:0];
        end
endmodule
