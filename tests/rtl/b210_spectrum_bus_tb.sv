`timescale 1ns/1ps
module b210_spectrum_bus_tb;
    reg clk = 0;
    always #5 clk = !clk;
    reg reset = 1;
    reg enabled = 0, out_ready = 0;
    reg [1:0] report_valid = 0, bin_valid = 0;
    wire [1:0] report_ready, bin_ready;
    wire [63:0] out_data;
    wire busy, out_valid, out_last;
    wire [97:0] meta0 = {64'd100, 32'd500, 2'd0};
    wire [97:0] meta1 = {64'd200, 32'd600, 2'd1};
    reg [9:0] index0 = 0, index1 = 0;
    wire [37:0] mean0 = {28'd0, index0}, mean1 = {18'd0, index1, 10'd0};
    wire [37:0] peak0 = mean0 + 1'b1, peak1 = mean1 + 1'b1;
    integer file, cycle = 0, packets = 0;

    b210_spectrum_bus dut (
        .clk(clk), .reset(reset), .enabled(enabled),
        .report_valid(report_valid), .report_ready(report_ready),
        .report_meta({meta1, meta0}), .report_sequence({32'd81, 32'd71}),
        .report_dropped({32'd1, 32'd0}),
        .bin_valid(bin_valid), .bin_ready(bin_ready),
        .bin_mean({mean1, mean0}), .bin_peak({peak1, peak0}),
        .busy(busy), .out_data(out_data), .out_valid(out_valid),
        .out_last(out_last), .out_ready(out_ready)
    );

    always @(negedge clk)
        out_ready = cycle % 13 > 4;

    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (!reset) begin
            if (&report_ready || &bin_ready)
                $fatal(1, "Both radios were selected together");
            if (|report_ready) begin
                report_valid <= report_valid & ~report_ready;
                bin_valid <= bin_valid | report_ready;
                if (report_ready !== (packets == 0 ? 2'b01 : 2'b10))
                    $fatal(1, "Report admission changed radio out of order");
            end
            if (bin_ready[0] && bin_valid[0]) begin
                index0 <= index0 + 1'b1;
                if (&index0)
                    bin_valid[0] <= 0;
            end
            if (bin_ready[1] && bin_valid[1]) begin
                index1 <= index1 + 1'b1;
                if (&index1)
                    bin_valid[1] <= 0;
            end
            if (out_valid && out_ready) begin
                $fdisplay(file, "%h %b", out_data, out_last);
                if (out_last)
                    packets <= packets + 1;
            end
        end
    end

    initial begin
        file = $fopen("output.txt", "w");
        repeat (6) @(negedge clk);
        reset = 0;
        enabled = 1;
        report_valid = 2'b11;
        @(negedge clk);
        wait (!busy);
        if (packets != 16 || (|bin_valid))
            $fatal(1, "Incomplete two-radio output");
        $display("SPECTRUM_BUS_PASS");
        $finish;
    end
    initial begin
        #150000 $fatal(1, "Timed out");
    end
endmodule
