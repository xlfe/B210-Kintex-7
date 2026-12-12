`timescale 1ns/1ps
module b210_mixed_gpif_tb;
    reg radio_clk = 0, bus_clk = 0, gpif_clk = 0;
    always #8 radio_clk = !radio_clk;
    always #5 bus_clk = !bus_clk;
    always #7 gpif_clk = !gpif_clk;
    reg reset = 1, active = 0, consume = 0;
    reg spectrum_in = 0, narrow_in = 0;
    reg [9:0] in_bin = 0;
    reg [31:0] iq = 0;
    reg [63:0] narrow_tick = 0;
    wire report_valid, report_ready, bin_valid, bin_ready, block_valid, block_ready, iq_valid, iq_ready;
    wire [97:0] report_meta;
    wire [31:0] report_seq, report_drop, block_sequence, block_epoch, block_dropped;
    wire [37:0] bin_mean, bin_peak;
    wire [63:0] block_tick, iq_pair;
    wire [7:0] block_decimation;
    wire [1:0] report_arm, bin_arm;
    wire [7:0] block_arm, iq_arm;
    wire [63:0] spectrum_data, narrow_data, feature_data, out_data;
    wire spectrum_valid, spectrum_last, spectrum_ready, narrow_valid, narrow_last, narrow_ready;
    wire feature_valid, feature_last, feature_ready, out_valid, out_last, out_ready;
    reg stock_valid = 0, stock_last;
    reg [63:0] stock_data;
    wire stock_ready;

    b210_spectrum_report_fifo spectrum_queue (
        .reset(reset), .radio_clk(radio_clk), .enabled(active), .in_valid(spectrum_in),
        .in_bin(in_bin), .in_mean({28'd1, in_bin}), .in_peak({28'd2, in_bin}),
        .in_meta({64'd473, 32'd51, 2'b0}), .bus_clk(bus_clk), .bus_reset(reset),
        .report_valid(report_valid), .report_ready(report_ready), .report_meta(report_meta),
        .report_sequence(report_seq), .report_dropped(report_drop), .bin_valid(bin_valid),
        .bin_ready(bin_ready), .bin_mean(bin_mean), .bin_peak(bin_peak)
    );
    assign report_ready = report_arm[0];
    assign bin_ready = bin_arm[0];
    b210_spectrum_bus spectrum (
        .clk(bus_clk), .reset(reset), .enabled(active), .report_valid({1'b0, report_valid}),
        .report_ready(report_arm), .report_meta({98'd0, report_meta}),
        .report_sequence({32'd0, report_seq}), .report_dropped({32'd0, report_drop}),
        .bin_valid({1'b0, bin_valid}), .bin_ready(bin_arm),
        .bin_mean({38'd0, bin_mean}), .bin_peak({38'd0, bin_peak}),
        .out_data(spectrum_data), .out_valid(spectrum_valid), .out_last(spectrum_last), .out_ready(spectrum_ready)
    );

    b210_narrowband_block_fifo narrow_queue (
        .radio_clk(radio_clk), .radio_reset(reset), .enabled(active), .seal(1'b0),
        .in_valid(narrow_in), .in_iq(iq), .in_tick(narrow_tick), .in_epoch(32'd67), .in_decimation(8'd56),
        .bus_clk(bus_clk), .bus_reset(reset), .block_valid(block_valid), .block_ready(block_ready),
        .block_sequence(block_sequence), .block_epoch(block_epoch), .block_dropped(block_dropped),
        .block_tick(block_tick), .block_decimation(block_decimation),
        .iq_valid(iq_valid), .iq_ready(iq_ready), .iq_pair(iq_pair)
    );
    assign block_ready = block_arm[0];
    assign iq_ready = iq_arm[0];
    b210_narrowband_bus narrowband (
        .clk(bus_clk), .reset(reset), .enabled(active), .block_valid({7'd0, block_valid}),
        .block_barrier(8'd0), .block_ready(block_arm),
        .block_sequence({224'd0, block_sequence}), .block_epoch({224'd0, block_epoch}),
        .block_dropped({224'd0, block_dropped}), .block_tick({448'd0, block_tick}),
        .block_decimation({56'd0, block_decimation}), .iq_valid({7'd0, iq_valid}),
        .iq_ready(iq_arm), .iq_pair({448'd0, iq_pair}), .out_valid(narrow_valid),
        .out_last(narrow_last), .out_data(narrow_data), .out_ready(narrow_ready)
    );
    b210_rx_extension_mux #(.ROUND_ROBIN(1)) features (
        .clk(bus_clk), .reset(reset), .stock_data(spectrum_data), .stock_valid(spectrum_valid),
        .stock_last(spectrum_last), .stock_ready(spectrum_ready), .extension_data(narrow_data),
        .extension_valid(narrow_valid), .extension_last(narrow_last), .extension_ready(narrow_ready),
        .out_data(feature_data), .out_valid(feature_valid), .out_last(feature_last), .out_ready(feature_ready)
    );
    b210_rx_extension_mux stock_first (
        .clk(bus_clk), .reset(reset), .stock_data(stock_data), .stock_valid(stock_valid),
        .stock_last(stock_last), .stock_ready(stock_ready), .extension_data(feature_data),
        .extension_valid(feature_valid), .extension_last(feature_last), .extension_ready(feature_ready),
        .out_data(out_data), .out_valid(out_valid), .out_last(out_last), .out_ready(out_ready)
    );

    wire gpif_input_ready, gpif_valid, gpif_last;
    wire [31:0] gpif_data;
    integer cycle = 0, packets = 0;
    wire sink_ready = cycle % 19 < 7;
    assign out_ready = gpif_input_ready && consume;
    fifo64_to_gpif2 #(.FIFO_SIZE(14), .MTU(12)) endpoint (
        .fifo_clk(bus_clk), .fifo_rst(reset),
        .i_tdata(out_data), .i_tlast(out_last), .i_tvalid(out_valid && consume),
        .i_tready(gpif_input_ready), .gpif_clk(gpif_clk), .gpif_rst(reset),
        .o_tdata(gpif_data), .o_tlast(gpif_last), .o_tvalid(gpif_valid), .o_tready(sink_ready)
    );
    always @(posedge gpif_clk) begin
        cycle <= cycle + 1;
        if (!reset && gpif_valid && sink_ready) begin
            $display("GPIF %08h %b", gpif_data, gpif_last);
            if (gpif_last) packets <= packets + 1;
        end
    end

    task stock(input integer index);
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

    integer n;
    reg signed [15:0] i, q;
    initial begin
        repeat (30) @(negedge radio_clk);
        reset = 0;
        repeat (40) @(negedge radio_clk);
        active = 1;
        stock_valid = 1;
        stock_last = 0;
        stock_data = 64'h20000010000000a0;
        for (n = 0; n < 1024; n = n + 1) begin
            spectrum_in = 1;
            in_bin = n[9:0];
            @(negedge radio_clk);
        end
        spectrum_in = 0;
        wait (spectrum_valid);
        @(negedge radio_clk);
        for (n = 0; n < 128; n = n + 1) begin
            narrow_in = 1;
            i = n - 64;
            q = -i;
            iq = {q, i};
            narrow_tick = 3000 + n * 56;
            @(negedge radio_clk);
        end
        narrow_in = 0;
        wait (spectrum_valid && narrow_valid);
        @(negedge bus_clk);
        consume = 1;
        do @(posedge bus_clk); while (!stock_ready);
        @(negedge bus_clk);
        stock_data = 64'hfedcba9876543210;
        stock_last = 1;
        do @(posedge bus_clk); while (!stock_ready);
        @(negedge bus_clk);
        stock_valid = 0;
        wait (spectrum_valid && spectrum_ready && !spectrum_last);
        repeat (8) @(negedge bus_clk);
        stock(1);
        wait (packets == 11);
        repeat (40) @(negedge gpif_clk);
        $display("C2C_MIXED_GPIF_PASS");
        $finish;
    end
    initial #200000 $fatal(1, "GPIF timeout");
endmodule
