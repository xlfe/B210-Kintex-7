
//
// Copyright 2013 Ettus Research LLC
// Copyright 2018 Ettus Research, a National Instruments Company
//
// SPDX-License-Identifier: LGPL-3.0-or-later
//


//create a compressed vita based uart data interface

module cvita_uart
#(
    parameter SIZE = 0,
    parameter [15:0] FIXED_RX_CLKDIV = 0,
    parameter NMEA_GP_ALIAS = 0
)
(
    //clocking interface
    input clk, input rst,

    //uart interface
    input rxd, output txd,

    //chdr fifo input
    input [63:0] i_tdata,
    input i_tlast,
    input i_tvalid,
    output i_tready,

    //chdr fifo output
    output [63:0] o_tdata,
    output o_tlast,
    output o_tvalid,
    input o_tready
);

    reg [31:0] sid;

    //baud clock divider
    reg [15:0] clkdiv;

    //hold rx in disable until a tx event
    reg rxd_enable;

    //==================================================================
    //== RXD capture and packet generation interface
    //==================================================================
    wire [7:0] rx_char, packet_char;
    wire packet_empty;
    wire fifo_empty;
    wire fifo_read;
    reg [11:0] seqnum;
    wire pgen_trigger;
    wire pgen_done;

    //rx uart capture
    simple_uart_rx #(.SIZE(SIZE)) simple_uart_rx
    (
        .clk(clk), .rst(rst | ~rxd_enable),
        .fifo_out(rx_char), .fifo_read(fifo_read), .fifo_level(), .fifo_empty(fifo_empty),
        .clkdiv(FIXED_RX_CLKDIV == 0 ? clkdiv : FIXED_RX_CLKDIV), .rx(rxd)
    );

    //packet generation - holds rx character
    context_packet_gen context_packet_gen
    (
        .clk(clk), .reset(rst), .clear(1'b0),
        .trigger(pgen_trigger),
        .seqnum(seqnum),
        .sid({sid[15:0], sid[31:16]}),
        .body({56'b0, packet_char}),
        .vita_time(64'b0),

        .done(pgen_done),
        .o_tdata(o_tdata), .o_tlast(o_tlast), .o_tvalid(o_tvalid), .o_tready(o_tready)
    );

    //state machine to manage pgen and rx uart
    reg [1:0] rxd_state;
    localparam RXD_STATE_RECV_CHAR = 0;
    localparam RXD_STATE_PGEN_TRIG = 1;
    localparam RXD_STATE_WAIT_DONE = 2;
    localparam RXD_STATE_READ_FIFO = 3;

    generate
      if (NMEA_GP_ALIAS) begin : nmea_compat
        wire filter_ready;
        nmea_gp_alias filter (
          .clk(clk), .rst(rst | ~rxd_enable),
          .in_byte(rx_char), .in_valid(!fifo_empty), .in_ready(filter_ready),
          .out_byte(packet_char), .out_empty(packet_empty),
          .out_ready(rxd_state == RXD_STATE_READ_FIFO)
        );
        assign fifo_read = filter_ready && !fifo_empty;
      end else begin : raw_uart
        assign packet_char = rx_char;
        assign packet_empty = fifo_empty;
        assign fifo_read = (rxd_state == RXD_STATE_READ_FIFO) || !rxd_enable;
      end
    endgenerate

    always @(posedge clk) begin
        if (rst) begin
            seqnum <= 12'b0;
            rxd_state <= RXD_STATE_RECV_CHAR;
        end
        else case (rxd_state)

        RXD_STATE_RECV_CHAR: begin
            if (!packet_empty && rxd_enable) rxd_state <= RXD_STATE_PGEN_TRIG;
        end

        RXD_STATE_PGEN_TRIG: begin
            rxd_state <= RXD_STATE_WAIT_DONE;
        end

        RXD_STATE_WAIT_DONE: begin
            if (pgen_done) rxd_state <= RXD_STATE_READ_FIFO;
        end

        RXD_STATE_READ_FIFO: begin
            rxd_state <= RXD_STATE_RECV_CHAR;
            seqnum <= seqnum + 1'b1;
        end

        endcase //rxd_state
    end

    assign pgen_trigger = (rxd_state == RXD_STATE_PGEN_TRIG);

    //==================================================================
    //== TXD generation and packet control interface
    //==================================================================
    wire [7:0] tx_char;
    wire fifo_write;
    wire fifo_full;

    simple_uart_tx #(.SIZE(SIZE)) simple_uart_tx
    (
        .clk(clk), .rst(rst),
        .fifo_in(tx_char), .fifo_write(fifo_write), .fifo_level(), .fifo_full(fifo_full),
        .clkdiv(clkdiv), .baudclk(), .tx(txd)
    );

    //state machine to manage control and tx uart
    reg [1:0] txd_state;
    localparam TXD_STATE_RECV_CHDR = 0;
    localparam TXD_STATE_RECV_TIME = 1;
    localparam TXD_STATE_RECV_BODY = 2;
    localparam TXD_STATE_DROP_FIFO = 3;

    always @(posedge clk) begin
        if (rst) begin;
            txd_state <= TXD_STATE_RECV_CHDR;
            rxd_enable <= 1'b0;
        end
        if (i_tvalid && i_tready) case (txd_state)

        TXD_STATE_RECV_CHDR: begin
            txd_state <= (i_tdata[61])? TXD_STATE_RECV_TIME : TXD_STATE_RECV_BODY;
            sid <= i_tdata[31:0];
        end

        TXD_STATE_RECV_TIME: begin
            txd_state <= TXD_STATE_RECV_BODY;
        end

        TXD_STATE_RECV_BODY: begin
            txd_state <= (i_tlast)? TXD_STATE_RECV_CHDR : TXD_STATE_DROP_FIFO;
            clkdiv <= i_tdata[47:32];
            rxd_enable <= 1'b1;
        end

        TXD_STATE_DROP_FIFO: begin
            if (i_tlast) txd_state <= TXD_STATE_RECV_CHDR;
        end

        endcase //txd_state
    end

    assign tx_char = i_tdata[7:0];
    assign fifo_write = (txd_state == TXD_STATE_RECV_BODY) && i_tvalid && i_tready;
    assign i_tready = !fifo_full;

endmodule // cvita_uart

// Stock UHD's GPS time and lock sensors request the GP talker IDs.
// Change only valid, complete GNGGA/GNRMC lines and preserve all other bytes.
module nmea_gp_alias (
    input clk, input rst,
    input [7:0] in_byte, input in_valid, output in_ready,
    output reg [7:0] out_byte, output out_empty, input out_ready
);
    localparam [6:0] LAST_SLOT = 7'd127;
    reg [7:0] bytes [0:127];
    reg [6:0] write_pos, read_pos, checksum_pos;
    reg draining, continued, rewrite, saw_checksum;
    reg [7:0] checksum;
    reg [55:0] header;
    reg [31:0] previous;
    reg [7:0] replacement;

    wire [23:0] suffix = previous[7:0] == 8'h0d ? previous[31:8] : previous[23:0];
    wire [6:0] suffix_pos = write_pos - (previous[7:0] == 8'h0d ? 7'd4 : 7'd3);

    function [4:0] decode_hex(input [7:0] digit);
        if (digit >= "0" && digit <= "9") decode_hex = digit - "0";
        else if (digit >= "A" && digit <= "F") decode_hex = digit - "A" + 5'd10;
        else if (digit >= "a" && digit <= "f") decode_hex = digit - "a" + 5'd10;
        else decode_hex = 5'h10;
    endfunction

    function [7:0] encode_hex(input [3:0] digit);
        encode_hex = digit < 10 ? "0" + digit : "A" + digit - 10;
    endfunction

    wire [4:0] hex_high = decode_hex(suffix[15:8]);
    wire [4:0] hex_low = decode_hex(suffix[7:0]);
    wire navigation_header = header == "$GNGGA," || header == "$GNRMC,";

    assign in_ready = !rst && !draining;
    assign out_empty = !draining;

    always @* begin
        out_byte = bytes[read_pos];
        if (rewrite) begin
            if (read_pos == 7'd2) out_byte = "P";
            else if (read_pos == checksum_pos + 7'd1) out_byte = encode_hex(replacement[7:4]);
            else if (read_pos == checksum_pos + 7'd2) out_byte = encode_hex(replacement[3:0]);
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            write_pos <= 0;
            read_pos <= 0;
            checksum_pos <= 0;
            draining <= 0;
            continued <= 0;
            rewrite <= 0;
            saw_checksum <= 0;
            checksum <= 0;
            header <= 0;
            previous <= 0;
            replacement <= 0;
        end else if (in_ready && in_valid) begin
            bytes[write_pos] <= in_byte;
            if (write_pos < 7'd7) header <= {header[47:0], in_byte};
            previous <= {previous[23:0], in_byte};
            if (!saw_checksum && write_pos != 0) begin
                if (in_byte == "*") begin
                    checksum_pos <= write_pos;
                    saw_checksum <= 1;
                end else checksum <= checksum ^ in_byte;
            end
            if (in_byte == 8'h0a || write_pos == LAST_SLOT) begin
                draining <= 1;
                continued <= in_byte != 8'h0a;
                rewrite <= !continued && in_byte == 8'h0a && write_pos >= 10 &&
                           navigation_header && saw_checksum && checksum_pos == suffix_pos &&
                           suffix[23:16] == "*" && !hex_high[4] && !hex_low[4] &&
                           checksum == {hex_high[3:0],hex_low[3:0]};
                replacement <= checksum ^ "N" ^ "P";
            end else write_pos <= write_pos + 7'd1;
        end else if (draining && out_ready) begin
            if (read_pos == write_pos) begin
                write_pos <= 0;
                read_pos <= 0;
                draining <= 0;
                rewrite <= 0;
                saw_checksum <= 0;
                checksum <= 0;
                previous <= 0;
            end else read_pos <= read_pos + 7'd1;
        end
    end
endmodule
