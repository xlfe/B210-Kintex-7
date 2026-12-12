// SPDX-License-Identifier: LGPL-3.0-or-later
// Arbitrate at packet boundaries in the bus clock domain. Extension
// packets share round-robin service when the ordinary stream leaves room.
module capability_c0_output_mux (
    input wire clk, reset,
    input wire [63:0] ordinary_data,
    input wire ordinary_valid, ordinary_last,
    output wire ordinary_ready,
    // Source 0 is narrowband. Sources 1 and 2 are the spectrum radios.
    input wire [2:0][63:0] extension_data,
    input wire [2:0] extension_valid, extension_last,
    output wire [2:0] extension_ready,
    output wire [63:0] out_data,
    output wire out_valid, out_last,
    input wire out_ready
);
    wire [63:0] shared_data;
    wire shared_valid, shared_last, shared_ready;

    axi_mux4 extension_mux (
        .clk(clk), .reset(reset), .clear(1'b0),
        .i0_tdata(extension_data[0]), .i0_tvalid(extension_valid[0]),
        .i0_tlast(extension_last[0]), .i0_tready(extension_ready[0]),
        .i1_tdata(extension_data[1]), .i1_tvalid(extension_valid[1]),
        .i1_tlast(extension_last[1]), .i1_tready(extension_ready[1]),
        .i2_tdata(extension_data[2]), .i2_tvalid(extension_valid[2]),
        .i2_tlast(extension_last[2]), .i2_tready(extension_ready[2]),
        .i3_tdata(64'd0), .i3_tvalid(1'b0), .i3_tlast(1'b0), .i3_tready(),
        .o_tdata(shared_data), .o_tvalid(shared_valid),
        .o_tlast(shared_last), .o_tready(shared_ready)
    );

    axi_mux4 #(.PRIO(1)) ordinary_mux (
        .clk(clk), .reset(reset), .clear(1'b0),
        .i0_tdata(ordinary_data), .i0_tvalid(ordinary_valid),
        .i0_tlast(ordinary_last), .i0_tready(ordinary_ready),
        .i1_tdata(shared_data), .i1_tvalid(shared_valid),
        .i1_tlast(shared_last), .i1_tready(shared_ready),
        .i2_tdata(64'd0), .i2_tvalid(1'b0), .i2_tlast(1'b0), .i2_tready(),
        .i3_tdata(64'd0), .i3_tvalid(1'b0), .i3_tlast(1'b0), .i3_tready(),
        .o_tdata(out_data), .o_tvalid(out_valid), .o_tlast(out_last), .o_tready(out_ready)
    );
endmodule
