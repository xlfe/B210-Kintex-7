// SPDX-License-Identifier: LGPL-3.0-or-later
// Symmetric Q15 FIR. Coefficients are installed while the stream is stopped
// and kept stable until the last valid output. The delay line advances only
// when an input sample is present.
module b210_cic_compensation_fir (
    input wire clk, reset,
    input wire in_valid,
    input wire signed [23:0] in_sample,
    input wire [107:0] coefficients,
    output reg out_valid = 0,
    output reg signed [23:0] out_sample = 0
);
    localparam ACC_WIDTH = 45;
    reg signed [23:0] history [0:9];
    reg signed [24:0] folded [0:5];
    reg signed [42:0] products [0:5];
    reg signed [ACC_WIDTH-1:0] sums [0:2];
    reg signed [ACC_WIDTH-1:0] accumulator;
    reg [3:0] stages_valid = 0;
    wire signed [ACC_WIDTH-1:0] floor_code = accumulator >>> 15;
    wire increment = accumulator[14] && (|accumulator[13:0] || floor_code[0]);
    wire signed [ACC_WIDTH-1:0] rounded = floor_code + $signed({{(ACC_WIDTH-1){1'b0}}, increment});
    localparam signed [ACC_WIDTH-1:0] MIN_CODE = -45'sd8388608;
    localparam signed [ACC_WIDTH-1:0] MAX_CODE = 45'sd8388607;
    integer n;

    always @(posedge clk) begin
        if (reset) begin
            for (n = 0; n < 10; n = n + 1)
                history[n] <= 0;
            stages_valid <= 0;
            out_valid <= 0;
            out_sample <= 0;
        end else begin
            stages_valid <= {stages_valid[2:0], in_valid};
            out_valid <= stages_valid[3];
            if (in_valid) begin
                history[0] <= in_sample;
                for (n = 1; n < 10; n = n + 1)
                    history[n] <= history[n-1];
                folded[0] <= $signed(in_sample) + $signed(history[9]);
                for (n = 1; n < 5; n = n + 1)
                    folded[n] <= $signed(history[n-1]) + $signed(history[9-n]);
                folded[5] <= {history[4][23], history[4]};
            end
            for (n = 0; n < 6; n = n + 1)
                products[n] <= folded[n] * $signed(coefficients[n*18 +: 18]);
            for (n = 0; n < 3; n = n + 1)
                sums[n] <= $signed({{2{products[2*n][42]}}, products[2*n]}) +
                           $signed({{2{products[2*n+1][42]}}, products[2*n+1]});
            accumulator <= sums[0] + sums[1] + sums[2];

            if (stages_valid[3])
                if (rounded > MAX_CODE)
                    out_sample <= MAX_CODE[23:0];
                else if (rounded < MIN_CODE)
                    out_sample <= MIN_CODE[23:0];
                else
                    out_sample <= rounded[23:0];
        end
    end
endmodule
