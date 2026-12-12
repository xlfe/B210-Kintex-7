`timescale 1ns/1ps
module b210_spectrum_fft_tb #(
    parameter LOG_N = 10,
    parameter REPORTS = 20,
    parameter AVERAGE_LOG2 = 0
);
    localparam N = 1 << LOG_N;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, in_valid = 0;
    reg signed [11:0] in_i, in_q;
    reg [63:0] in_tick;
    reg [31:0] in_tag;
    wire out_valid, schedule_error;
    wire [LOG_N-1:0] out_bin;
    wire [37:0] out_power, out_peak;
    wire [97:0] out_meta;
    if (AVERAGE_LOG2 != 0) begin : aggregate
        b210_spectrum_analyser #(.LOG_N(LOG_N), .AVERAGE_LOG2(AVERAGE_LOG2)) dut (
            .clk(clk), .reset(reset), .in_valid(in_valid), .in_i(in_i), .in_q(in_q),
            .in_tick(in_tick), .in_tag(in_tag), .out_valid(out_valid), .out_bin(out_bin),
            .out_mean(out_power), .out_peak(out_peak), .out_meta(out_meta),
            .schedule_error(schedule_error)
        );
    end else begin : raw
        b210_spectrum_fft #(.LOG_N(LOG_N)) dut (.*);
        assign out_peak = out_power;
    end
    integer expected_file, inputs, samples = 0, row;
    integer cycle = 0, last_output, expected_gap;
    reg [63:0] previous_frame_tick;
    reg [LOG_N-1:0] expected_bin;
    reg [37:0] expected_power, expected_peak;
    reg [97:0] expected_meta;
    initial begin
        expected_file = $fopen("expected.txt", "r");
        inputs = $fopen("inputs.txt", "r");
        if (!expected_file || !inputs) $fatal(1, "Missing test vectors");
        repeat (2) @(negedge clk);
        reset = 0;
        while (!$feof(inputs)) begin
            row = $fscanf(inputs, "%d %h %h %h %h\n", in_valid, in_i, in_q, in_tick, in_tag);
            if (row != 5) $fatal(1, "Invalid stimulus");
            @(negedge clk);
        end
        in_valid = 0;
        repeat ((3*LOG_N+4)*N) @(negedge clk);
        if (samples != REPORTS*N) $fatal(1, "Expected %0d bins, got %0d", REPORTS*N, samples);
        $display("SPECTRUM_FFT_PASS bins=%0d", samples);
        $finish;
    end

    always @(posedge clk) begin
        #1;
        cycle++;
        if (!reset && schedule_error)
            $fatal(1, "FFT frame buffers overlapped");
        if (!reset && out_valid) begin
            if ($fscanf(expected_file, "%h %h %h %h\n", expected_bin, expected_power, expected_peak, expected_meta) != 4)
                $fatal(1, "Unexpected bin");
            if (out_bin !== expected_bin || out_power !== expected_power || out_peak !== expected_peak || out_meta !== expected_meta)
                $fatal(1, "Bin %0d: got %h %h %h expected %h %h %h", samples,
                    out_bin, out_power, out_meta, expected_bin, expected_power, expected_meta);
            expected_gap = 1;
            if (out_bin == 0) begin
                if (samples != 0)
                    expected_gap += int'(out_meta[97:34] - previous_frame_tick) - N;
                previous_frame_tick = out_meta[97:34];
            end
            if (samples != 0 && cycle - last_output != expected_gap)
                $fatal(1, "Output cadence changed at bin %0d of frame %0d", out_bin, samples / N);
            last_output = cycle;
            samples++;
        end
    end
endmodule
