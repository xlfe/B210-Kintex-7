// SPDX-License-Identifier: LGPL-3.0-or-later
// Select a symmetric coefficient row while RX is stopped. The rate and
// halfband code are the settings from the assembled DDC.
module b210_cic_compensation_bank #(
    parameter ROM_FILE = "cic_compensation.mem"
) (
    input wire clk, reset, run, requested_enable,
    input wire [7:0] cic_rate,
    input wire [1:0] halfband_code,
    output reg active = 0,
    output reg [107:0] coefficients = 0
);
    reg [107:0] rom [0:511];
    initial $readmemh(ROM_FILE, rom);

    // In the current DDC 01 and 00 both select the CIC-only output.
    wire [1:0] halfbands = halfband_code == 2'b11 ? 2'd2 :
                            halfband_code == 2'b10 ? 2'd1 : 2'd0;
    wire supported_rate = cic_rate >= 2 && cic_rate <= 128;
    wire [8:0] address = {halfbands, cic_rate[6:0]};

    always @(posedge clk)
        if (reset) begin
            active <= 0;
            coefficients <= 0;
        end else if (!run) begin
            active <= requested_enable && supported_rate;
            coefficients <= supported_rate ? rom[address] : 108'd0;
        end
endmodule
