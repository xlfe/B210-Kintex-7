`timescale 1ns/1ps
module b210_spectrum_packetiser_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1, enabled = 0, report_valid = 0, bin_valid = 0, out_ready = 0;
    reg report_channel;
    reg [31:0] report_sequence, report_tag, report_dropped;
    reg [63:0] report_tick;
    reg [4:0] report_average_log2;
    reg [1:0] report_flags;
    reg [37:0] bin_mean, bin_peak;
    wire report_ready, bin_ready, out_valid, out_last, busy;
    wire [63:0] out_data;
    b210_spectrum_packetiser #(.FIRST_PACKET_SEQUENCE(32'hfffffffc)) dut (.*);

    integer cycle = 0, word_count = 0, bin_count = 0, output_file;
    reg stalled = 0;
    reg [64:0] held;
    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (!reset) begin
            if (stalled && {out_valid, out_last, out_data} !== {1'b1, held})
                $fatal(1, "Changed data under backpressure");
            stalled <= out_valid && !out_ready;
            if (out_valid && !out_ready)
                held <= {out_last, out_data};
            if (out_valid && out_ready) begin
                $fdisplay(output_file, "%h %b", out_data, out_last);
                word_count <= word_count + 1;
            end
            if (bin_valid && bin_ready)
                bin_count <= bin_count + 1;
        end
    end

    always @(negedge clk)
        out_ready = (cycle % 11 < 7 && cycle % 71 > 8);

    task send_report(input integer channel);
        integer i;
        report_channel = channel[0];
        report_sequence = 32'hfffffff0 + channel;
        report_tag = 32'hb2100100 + channel;
        report_tick = 64'hf000000012345670 + 64'(channel);
        report_dropped = 32'd3 + channel;
        report_average_log2 = 5'd9;
        report_flags = channel == 0 ? 2'b01 : 2'b10;
        report_valid = 1;
        do @(posedge clk); while (!report_ready);
        @(negedge clk);
        report_valid = 0;
        if (channel == 0)
            enabled = 0;
        for (i = 0; i < 1024; i++) begin
            if (i % 53 == 1) begin
                bin_valid = 0;
                repeat (3) @(negedge clk);
            end
            bin_valid = 1;
            bin_mean = 38'h100000000 + 38'(i);
            bin_peak = 38'h2000000000 - 38'(i);
            do @(posedge clk); while (!bin_ready);
            @(negedge clk);
        end
        bin_valid = 0;
    endtask

    initial begin
        output_file = $fopen("output.txt", "w");
        if (!output_file) $fatal(1, "Cannot open output");
        repeat (3) @(negedge clk);
        reset = 0;
        report_valid = 1;
        repeat (4) @(negedge clk);
        if (out_valid || report_ready) $fatal(1, "Admitted a report with no lease");
        enabled = 1;
        send_report(0);
        if (report_ready || out_valid) $fatal(1, "Lease stop did not block the next report");
        enabled = 1;
        send_report(1);
        if (bin_count != 2048 || word_count != 4192)
            $fatal(1, "Unexpected stream length: bin_count %0d words %0d", bin_count, word_count);
        $display("SPECTRUM_PACKETISER_PASS bins=%0d words=%0d", bin_count, word_count);
        $finish;
    end

    initial begin
        #250000 $fatal(1, "Timeout");
    end
endmodule
