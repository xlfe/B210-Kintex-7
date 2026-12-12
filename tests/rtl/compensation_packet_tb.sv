`timescale 1ns/1ps
module compensation_packet_path #(
    parameter ENABLE = 0,
    parameter WIDEBAND = 0
) (
    input clk, reset, set_stb,
    input [7:0] set_addr,
    input [31:0] set_data,
    input [63:0] vita_time,
    output [63:0] o_tdata,
    output o_tlast, o_tvalid
);
    wire run, eob, strobe, full, error;
    wire [11:0] seqnum;
    wire [31:0] sid;
    wire [23:0] sample_i, sample_q;
    wire [23:0] input_i = vita_time[23:0];
    new_rx_control #(.BASE(0)) control (
        .clk(clk), .reset(reset), .clear(1'b0),
        .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
        .vita_time(vita_time), .run(run), .eob(eob), .strobe(strobe), .full(full),
        .seqnum(seqnum), .sid(sid), .err_tvalid(error), .err_tready(1'b1)
    );
    if (WIDEBAND && ENABLE) begin : wideband
        b210_wideband_fir fir_i (
            .clk(clk), .reset(reset || !run), .in_valid(run),
            .input_code(input_i), .out_valid(strobe), .output_code(sample_i)
        );
        assign sample_q = 0;
    end else if (WIDEBAND) begin : wideband_bypass
        assign strobe = run;
        assign sample_i = input_i;
        assign sample_q = 0;
    end else begin : cic_compensation
        b210_cic_compensation compensation (
            .clk(clk), .reset(reset), .run(run), .requested_enable(ENABLE != 0),
            .cic_rate(8'd7), .halfband_code(2'd0),
            .in_valid(run && vita_time % 7 == 0), .in_i(input_i), .in_q(24'd0),
            .out_valid(strobe), .out_i(sample_i), .out_q(sample_q)
        );
    end
    new_rx_framer #(.BASE(4), .SAMPLE_FIFO_SIZE(5)) framer (
        .clk(clk), .reset(reset), .clear(1'b0),
        .set_stb(set_stb), .set_addr(set_addr), .set_data(set_data),
        .vita_time(vita_time), .run(run), .eob(eob), .strobe(strobe), .full(full),
        .sample({sample_i[15:0], sample_q[15:0]}), .seqnum(seqnum), .sid(sid),
        .o_tdata(o_tdata), .o_tlast(o_tlast), .o_tvalid(o_tvalid), .o_tready(1'b1)
    );
    always @(posedge clk)
        if (!reset && error) $fatal(1, "Unexpected RX control error");
endmodule

module compensation_packet_tb #(parameter WIDEBAND = 0);
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, set_stb = 0;
    reg [7:0] set_addr = 0;
    reg [31:0] set_data = 0;
    reg [63:0] vita_time = 0;
    always @(posedge clk) vita_time <= vita_time + 1;
    wire [63:0] data_word [0:1];
    wire [1:0] last, valid;
    genvar path;
    for (path = 0; path <= 1; path++) begin : paths
        compensation_packet_path #(.ENABLE(path), .WIDEBAND(WIDEBAND)) dut (
            .clk(clk), .reset(reset), .set_stb(set_stb), .set_addr(set_addr),
            .set_data(set_data), .vita_time(vita_time),
            .o_tdata(data_word[path]), .o_tlast(last[path]), .o_tvalid(valid[path])
        );
    end

    task write_setting(input [7:0] address, input [31:0] value);
        @(negedge clk);
        set_stb = 1;
        set_addr = address;
        set_data = value;
        @(negedge clk);
        set_stb = 0;
    endtask

    integer words [0:1];
    integer packets [0:1];
    reg [63:0] timestamps [0:1][0:1];

    always @(posedge clk)
        for (integer i = 0; i <= 1; i++)
            if (!reset && valid[i]) begin
                if (packets[i] >= 2) $fatal(1, "Unexpected trailing packet");
                case (words[i])
                    0: if (data_word[i][63:60] !== 4'b0011 ||
                           data_word[i][47:32] !== 16'd44)
                           $fatal(1, "Expected timestamped, seven-sample EOB packet");
                    1: timestamps[i][packets[i]] = data_word[i];
                    5: if (data_word[i][31:0] !== 0)
                           $fatal(1, "Last odd sample was not padded");
                    default: ;
                endcase
                if (last[i] !== (words[i] == 5))
                    $fatal(1, "Unexpected packet word count");
                if (last[i]) begin
                    words[i] = 0;
                    packets[i] = packets[i] + 1;
                end else words[i] = words[i] + 1;
            end

    initial begin
        for (integer i = 0; i <= 1; i++) begin
            words[i] = 0;
            packets[i] = 0;
        end
        repeat (3) @(negedge clk);
        reset = 0;
        write_setting(4, 64);
        write_setting(0, 7);
        write_setting(1, 0);
        write_setting(2, 100);
        write_setting(2, 190);
        repeat (270) @(negedge clk);
        if (packets[0] != 2 || packets[1] != 2)
            $fatal(1, "Timed finite bursts did not complete");
        for (integer i = 0; i <= 1; i++)
            if (timestamps[0][i] < (i == 0 ? 100 : 190) ||
                timestamps[1][i] !== timestamps[0][i] + (WIDEBAND ? 7 : 5))
                $fatal(1, "Unexpected timestamp: bypass=%0d enabled=%0d", timestamps[0][i], timestamps[1][i]);
        $display("RX_FILTER_PACKET_PASS wideband=%0d bypass=%0d,%0d enabled=%0d,%0d",
            WIDEBAND, timestamps[0][0], timestamps[0][1], timestamps[1][0], timestamps[1][1]);
        $finish;
    end
endmodule
