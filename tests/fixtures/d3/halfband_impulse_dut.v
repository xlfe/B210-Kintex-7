module halfband_impulse_dut (
    input wire clk, rst, nd, input wire [23:0] i, q,
    output wire ready1, ready2, valid1, valid2,
    output wire [46:0] out_i1, out_q1, out_i2, out_q2
);
    hbdec1 first (
        .clk(clk), .sclr(rst), .ce(1'b1), .coef_ld(1'b0), .coef_we(1'b0),
        .coef_din(18'b0), .rfd(ready1), .nd(nd), .din_1(i), .din_2(q),
        .rdy(), .data_valid(valid1), .dout_1(out_i1), .dout_2(out_q1)
    );
    hbdec2 second (
        .clk(clk), .sclr(rst), .ce(1'b1), .coef_ld(1'b0), .coef_we(1'b0),
        .coef_din(18'b0), .rfd(ready2), .nd(nd), .din_1(i), .din_2(q),
        .rdy(), .data_valid(valid2), .dout_1(out_i2), .dout_2(out_q2)
    );
endmodule
