`timescale 1ns/1ps
module b210_rx_extension_mux_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1;
    reg [63:0] stock_data = 0, extension_data = 0;
    reg stock_last = 0, stock_valid = 0;
    reg extension_last = 0, extension_valid = 0;
    wire stock_ready, extension_ready;
    wire [63:0] merged;
    wire merged_last, merged_valid, merged_ready;
    wire [31:0] gpif_word;
    wire gpif_last, gpif_valid;
    reg gpif_ready = 0;
    integer received = 0;
    reg [31:0] expected [0:13];
    localparam [13:0] EXPECTED_LAST = 14'h2882;

    b210_rx_extension_mux dut (
        .clk(clk), .reset(reset),
        .stock_data(stock_data), .stock_last(stock_last), .stock_valid(stock_valid),
        .stock_ready(stock_ready),
        .extension_data(extension_data), .extension_last(extension_last),
        .extension_valid(extension_valid), .extension_ready(extension_ready),
        .out_data(merged), .out_last(merged_last), .out_valid(merged_valid),
        .out_ready(merged_ready)
    );

    axi_fifo64_to_fifo32 width_converter (
        .clk(clk), .reset(reset), .clear(1'b0), .i_tdata(merged), .i_tuser(3'b0),
        .i_tlast(merged_last), .i_tvalid(merged_valid), .i_tready(merged_ready),
        .o_tdata(gpif_word), .o_tuser(), .o_tlast(gpif_last), .o_tvalid(gpif_valid),
        .o_tready(gpif_ready)
    );

    always @(posedge clk)
        if (!reset && gpif_valid && gpif_ready) begin
            if (received >= 14 || gpif_word !== expected[received] ||
                gpif_last !== EXPECTED_LAST[received])
                $fatal(1, "unexpected GPIF word %0d: %h last %b",
                       received, gpif_word, gpif_last);
            received = received + 1;
        end

    task stock_beat(input [63:0] data, input last);
        @(negedge clk);
        stock_data = data;
        stock_last = last;
        stock_valid = 1;
        do @(posedge clk); while (!stock_ready);
        @(negedge clk);
        stock_valid = 0;
    endtask

    task extension_beat(input [63:0] data, input last);
        @(negedge clk);
        extension_data = data;
        extension_last = last;
        extension_valid = 1;
        do @(posedge clk); while (!extension_ready);
        @(negedge clk);
        extension_valid = 0;
    endtask

    initial begin
        expected[0] = 32'h00000008; expected[1] = 32'h000000a0;
        expected[2] = 32'h20000018; expected[3] = 32'h000000c0;
        expected[4] = 32'hfedcba98; expected[5] = 32'h01234567;
        expected[6] = 32'h00000000; expected[7] = 32'h74736574;
        expected[8] = 32'h00000010; expected[9] = 32'h000000b0;
        expected[10] = 32'h12345678; expected[11] = 32'h87654321;
        expected[12] = 32'h00010008; expected[13] = 32'h000000a0;
        repeat (2) @(negedge clk);
        reset = 0;
        gpif_ready = 1;
        stock_beat({expected[0], expected[1]}, 1);
        gpif_ready = 0;
        fork
            begin
                extension_beat({expected[2], expected[3]}, 0);
                extension_beat({expected[4], expected[5]}, 0);
                extension_beat({expected[6], expected[7]}, 1);
            end
            begin
                repeat (3) @(negedge clk);
                stock_beat({expected[8], expected[9]}, 0);
                stock_beat({expected[10], expected[11]}, 1);
                stock_beat({expected[12], expected[13]}, 1);
            end
            begin
                repeat (6) @(negedge clk);
                if (!gpif_valid || gpif_word !== expected[2])
                    $fatal(1, "first beat changed while stalled");
                gpif_ready = 1;
                repeat (3) @(negedge clk);
                gpif_ready = 0;
                repeat (4) @(negedge clk);
                gpif_ready = 1;
            end
        join
        repeat (2) @(posedge clk);
        if (received != 14)
            $fatal(1, "expected fourteen words, saw %0d", received);
        $display("C0 RX extension mux passed");
        $finish;
    end

    initial begin
        #3000;
        $fatal(1, "timeout");
    end
endmodule
