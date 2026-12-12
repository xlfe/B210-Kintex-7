// SPDX-License-Identifier: LGPL-3.0-or-later
module b210_rx_extension_mux #(parameter ROUND_ROBIN = 0) (
    input wire clk,
    input wire reset,
    input wire [63:0] stock_data,
    input wire stock_last,
    input wire stock_valid,
    output wire stock_ready,
    input wire [63:0] extension_data,
    input wire extension_last,
    input wire extension_valid,
    output wire extension_ready,
    output wire [63:0] out_data,
    output wire out_last,
    output wire out_valid,
    input wire out_ready
);
    reg locked;
    reg locked_extension;
    reg prefer_extension;
    wire select_extension = locked ? locked_extension :
        !stock_valid || (ROUND_ROBIN && prefer_extension && extension_valid);

    assign out_data = select_extension ? extension_data : stock_data;
    assign out_last = select_extension ? extension_last : stock_last;
    assign out_valid = !reset && (select_extension ? extension_valid : stock_valid);
    assign stock_ready = !reset && !select_extension && out_ready;
    assign extension_ready = !reset && select_extension && out_ready;

    always @(posedge clk) begin
        if (reset) begin
            locked <= 1'b0;
            locked_extension <= 1'b0;
            prefer_extension <= 1'b0;
        end else if (out_valid) begin
            // Retain the selected source on a stall, including the first beat.
            locked <= !(out_ready && out_last);
            locked_extension <= select_extension;
            if (out_ready && out_last)
                prefer_extension <= !select_extension;
        end
    end
endmodule
