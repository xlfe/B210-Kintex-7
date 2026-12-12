`timescale 1ns/1ps
module b210_c0_transport_tb;
    reg clk = 0;
    always #5 clk = !clk;
`ifdef C0_VENDOR_CDC
    reg gpif_clk = 0;
    always #7 gpif_clk = !gpif_clk;
`else
    wire gpif_clk = clk;
`endif
    reg reset = 1, renew = 0, stop = 0, event_valid = 0;
    reg [63:0] stock_data = 0;
    reg stock_last = 0, stock_valid = 0;
    reg endpoint_ready = 0;

    wire [63:0] extension_data, merged_data;
    wire extension_last, extension_valid, extension_ready;
    wire merged_last, merged_valid, merged_ready, stock_ready;
    wire [31:0] endpoint_data, dropped;
    wire endpoint_last, endpoint_valid;
    wire active;
    integer received = 0;
    reg [31:0] expected [0:11];
    localparam [11:0] EXPECTED_LAST = 12'h828;

    b210_extension_probe #(.LEASE_CYCLES(12)) probe (
        .clk(clk), .reset(reset), .renew(renew), .stop(stop),
        .event_valid(event_valid), .event_timestamp(64'h1122334455667788),
        .event_payload(32'h1234beef), .active(active), .dropped(dropped),
        .out_data(extension_data), .out_last(extension_last),
        .out_valid(extension_valid), .out_ready(extension_ready)
    );

    b210_rx_extension_mux arbiter (
        .clk(clk), .reset(reset),
        .stock_data(stock_data), .stock_last(stock_last), .stock_valid(stock_valid),
        .stock_ready(stock_ready),
        .extension_data(extension_data), .extension_last(extension_last),
        .extension_valid(extension_valid), .extension_ready(extension_ready),
        .out_data(merged_data), .out_last(merged_last), .out_valid(merged_valid),
        .out_ready(merged_ready)
    );

`ifdef C0_VENDOR_CDC
    fifo64_to_gpif2 #(.FIFO_SIZE(14), .MTU(12)) gpif_rx (
        .fifo_clk(clk), .fifo_rst(reset), .gpif_clk(gpif_clk), .gpif_rst(reset),
        .i_tdata(merged_data), .i_tlast(merged_last), .i_tvalid(merged_valid),
        .i_tready(merged_ready),
        .o_tdata(endpoint_data), .o_tlast(endpoint_last), .o_tvalid(endpoint_valid),
        .o_tready(endpoint_ready)
    );
`else
    wire [31:0] split_data;
    wire split_last, split_valid, split_ready;
    axi_fifo64_to_fifo32 width_converter (
        .clk(clk), .reset(reset), .clear(1'b0), .i_tdata(merged_data), .i_tuser(3'b0),
        .i_tlast(merged_last), .i_tvalid(merged_valid), .i_tready(merged_ready),
        .o_tdata(split_data), .o_tuser(), .o_tlast(split_last), .o_tvalid(split_valid),
        .o_tready(split_ready)
    );

    axi_packet_gate #(.WIDTH(32), .SIZE(4), .USE_AS_BUFF(0)) gate (
        .clk(clk), .reset(reset), .clear(1'b0),
        .i_tdata(split_data), .i_tlast(split_last), .i_terror(1'b0),
        .i_tvalid(split_valid), .i_tready(split_ready),
        .o_tdata(endpoint_data), .o_tlast(endpoint_last), .o_tvalid(endpoint_valid),
        .o_tready(endpoint_ready)
    );

`endif

    always @(posedge gpif_clk)
        if (!reset && endpoint_valid && endpoint_ready) begin
            if (received >= 12 || endpoint_data !== expected[received] ||
                endpoint_last !== EXPECTED_LAST[received])
                $fatal(1, "GPIF word %0d: %h last=%b", received, endpoint_data, endpoint_last);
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

    initial begin
        expected[0] = 32'h20000010; expected[1] = 32'h000000a0;
        expected[2] = 32'h13579bdf; expected[3] = 32'h2468ace0;
        expected[4] = 32'h00000008; expected[5] = 32'h000000b0;
        expected[6] = 32'h20000018; expected[7] = 32'h000000c0;
        expected[8] = 32'h11223344; expected[9] = 32'h55667788;
        expected[10] = 32'h00000000; expected[11] = 32'h1234beef;

        repeat (2) @(negedge clk);
        reset = 0;
        repeat (20) @(negedge clk);
        event_valid = 1;
        stock_beat({expected[0], expected[1]}, 0);
        if (endpoint_valid || extension_valid || dropped)
            $fatal(1, "incomplete stock packet exposed or unleased event accepted");
        stock_beat({expected[2], expected[3]}, 1);
        event_valid = 0;

        // Hold the endpoint while the gate receives stock and extension traffic.
        fork
            stock_beat({expected[4], expected[5]}, 1);
            begin
                repeat (2) @(negedge clk);
                renew = 1;
                event_valid = 1;
                @(negedge clk);
                renew = 0;
                event_valid = 0;
                stop = 1;
                repeat (5) @(negedge clk);
                if (active)
                    $fatal(1, "probe still leased after stop");
                @(negedge gpif_clk);
                endpoint_ready = 1;
                repeat (5) @(negedge gpif_clk);
                endpoint_ready = 0;
                repeat (7) @(negedge gpif_clk);
                endpoint_ready = 1;
            end
        join
        wait (received == 12);
        repeat (5) @(negedge clk);
        if (extension_valid || endpoint_valid)
            $fatal(1, "unexpected packet after drain");
        $display("C0 combined RX transport passed");
        $finish;
    end

    initial begin
        #3000;
        $fatal(1, "timeout after %0d words", received);
    end
endmodule
