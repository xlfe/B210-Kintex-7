`timescale 1ns/1ps
module b210_spectrum_report_fifo_tb;
    reg radio_clk = 0, bus_clk = 0;
    always #8 radio_clk = !radio_clk;
    always #5 bus_clk = !bus_clk;
    reg reset = 1, enabled = 0, consume = 0, leased = 0;
    reg in_valid = 0;
    reg [9:0] in_bin;
    reg [37:0] in_mean, in_peak;
    reg [97:0] in_meta;
    wire [31:0] dropped, report_sequence, report_dropped;
    wire fault, report_valid, report_ready, bin_valid, bin_ready;
    wire [97:0] report_meta;
    wire [37:0] bin_mean, bin_peak;
    wire out_valid, out_last;
    wire extension_last, extension_valid, extension_ready, stock_ready;
    wire [63:0] extension_data;
    reg [63:0] stock_data;
    reg stock_valid = 0, stock_last;
    wire [63:0] out_data;
    wire out_ready;
    reg sink_ready = 0;

    reg bus_reset = 1;
    b210_spectrum_report_fifo queue (.*);
    wire [1:0] report_arm, bin_arm;
    wire busy;
    assign report_ready = report_arm[1];
    assign bin_ready = bin_arm[1];
    b210_spectrum_bus spectrum (
        .clk(bus_clk), .reset(reset), .enabled(leased),
        .report_valid({report_valid, 1'b0}), .report_ready(report_arm),
        .report_sequence({report_sequence, 32'd0}), .report_dropped({report_dropped, 32'd0}),
        .report_meta({report_meta, 98'd0}), .bin_valid({bin_valid, 1'b0}),
        .bin_ready(bin_arm), .bin_mean({bin_mean, 38'd0}), .bin_peak({bin_peak, 38'd0}),
        .busy(busy),
        .out_data(extension_data), .out_valid(extension_valid),
        .out_last(extension_last), .out_ready(extension_ready)
    );
    b210_rx_extension_mux stock_first (.clk(bus_clk), .*);

    integer packets = 0, cycle = 0, log_file;
    reg stalled = 0;
    reg [64:0] held;
    always @(negedge bus_clk)
        sink_ready = consume && cycle % 23 < 12 && cycle % 110 > 30;

    integer sink_words = 0;
`ifdef C2A_VENDOR_GPIF
    reg gpif_clk = 0;
    always #7 gpif_clk = !gpif_clk;
    wire gpif_input_ready, gpif_valid, gpif_last;
    wire [31:0] gpif_data;
    reg second_word = 0;
    reg [31:0] first_word;
    assign out_ready = gpif_input_ready && consume;
    fifo64_to_gpif2 #(.FIFO_SIZE(14), .MTU(12)) endpoint (
        .fifo_clk(bus_clk), .fifo_rst(reset),
        .i_tdata(out_data), .i_tlast(out_last), .i_tvalid(out_valid && consume),
        .i_tready(gpif_input_ready),
        .gpif_clk(gpif_clk), .gpif_rst(reset), .o_tdata(gpif_data),
        .o_tlast(gpif_last), .o_tvalid(gpif_valid), .o_tready(sink_ready)
    );
    always @(posedge gpif_clk)
        if (!reset && gpif_valid && sink_ready) begin
            sink_words <= sink_words + 1;
            second_word <= !second_word;
            if (!second_word) begin
                if (gpif_last) $fatal(1, "Unexpected half word at end of packet");
                first_word <= gpif_data;
            end else
                $fdisplay(log_file, "%h %b", {first_word, gpif_data}, gpif_last);
        end
`else
    assign out_ready = sink_ready;
    always @(posedge bus_clk)
        if (!reset && out_valid && out_ready) begin
            sink_words <= sink_words + 2;
            $fdisplay(log_file, "%h %b", out_data, out_last);
        end
`endif

    always @(posedge bus_clk) begin
        cycle <= cycle + 1;
        if (!reset) begin
            if (stalled && {out_valid, out_last, out_data} !== {1'b1, held})
                $fatal(1, "Output changed while stalled");
            stalled <= out_valid && !out_ready;
            if (out_valid && !out_ready)
                held <= {out_last, out_data};
            if (extension_valid && extension_ready && extension_last)
                packets <= packets + 1;
        end
    end

    task send_report(input integer seq, input reg stop_early);
        integer i;
        in_meta = {64'h1234567800000000 + 64'(seq), 32'hc2a05000 + seq, 2'b10};
        in_valid = 1;
        for (i = 0; i < 1024; i++) begin
            in_bin = i[9:0];
            in_mean = 38'h100000000 + 38'(i) + 38'(seq);
            in_peak = 38'h2000000000 - 38'(i);
            if (stop_early && i == 100)
                enabled = 0;
            @(negedge radio_clk);
        end
        in_valid = 0;
    endtask

    task send_stock(input integer index);
        @(negedge bus_clk);
        stock_valid = 1;
        stock_data = {32'h20000010 | (32'(index) << 16), 32'h000000a0};
        stock_last = 0;
        do @(posedge bus_clk); while (!stock_ready);
        @(negedge bus_clk);
        stock_data = 64'hfedcba9876543210 + 64'(index);
        stock_last = 1;
        do @(posedge bus_clk); while (!stock_ready);
        @(negedge bus_clk);
        stock_valid = 0;
    endtask

    initial begin
        wait (enabled);
        send_stock(0);
        wait (extension_valid && extension_ready && extension_last == 0);
        repeat (11) @(negedge bus_clk);
        send_stock(1);
    end

    initial begin
        log_file = $fopen("output.txt", "w");
        if (!log_file) $fatal(1, "Cannot open stream log");
        repeat (20) @(negedge radio_clk);
        reset = 0;
        repeat (5) @(negedge bus_clk);
        bus_reset = 0;
        repeat (32) @(negedge radio_clk);
        enabled = 1;
        leased = 1;
        send_report(0, 0);
        send_report(1, 0);
        repeat (8) @(negedge radio_clk);
        if (!busy || dropped !== 1 || fault)
            $fatal(1, "Expected one complete report and one pressure drop. valid=%b dropped=%0d fault=%b", busy, dropped, fault);
        // Start with a ready sink and stock packet already scheduled.
        consume = 1;
        leased = 1;
        wait (packets == 8);
        repeat (10) @(negedge radio_clk);
        send_report(2, 1);
        wait (extension_valid && extension_ready);
        leased = 0;
        send_report(3, 0);
        wait (packets == 16);
        @(negedge radio_clk);
        // A report captured while lease stop is in flight must be drained
        // without appearing on a future lease.
        enabled = 1;
        send_report(4, 0);
        enabled = 0;
        wait (busy);
        wait (!busy);
        wait (sink_words == 8392);
        repeat (70) @(negedge bus_clk);
        if (dropped !== 1 || fault || report_valid || bin_valid || out_valid)
            $fatal(1, "Expected queue to drain after the lease stopped");
        $display("SPECTRUM_REPORT_FIFO_PASS packets=%0d dropped=%0d", packets, dropped);
        $finish;
    end
    initial begin
        #400000 $fatal(1, "Timed out: packets=%0d endpoint=%0d busy=%b valid=%b bin=%b",
                       packets, sink_words, busy, report_valid, bin_valid);
    end
endmodule
