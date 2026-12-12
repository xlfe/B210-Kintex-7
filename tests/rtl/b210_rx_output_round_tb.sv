`timescale 1ns/1ps
module b210_rx_output_round_tb;
    reg clk = 0;
    reg reset, rne_enable, strobe_in;
    reg [32:0] sample;
    reg [15:0] expected;
    reg expected_strobe;
    wire [15:0] result;
    wire result_strobe;
    integer fd, fields, row = 0;

    round_sd #(.WIDTH_IN(33), .WIDTH_OUT(16), .ENABLE_RNE(1)) dut (
        .clk(clk), .reset(reset), .rne_enable(rne_enable),
        .in(sample), .strobe_in(strobe_in), .out(result), .strobe_out(result_strobe)
    );

    initial begin
        fd = $fopen("vectors.txt", "r");
        if (!fd)
            $fatal(1, "Could not open feedback vectors");
        while (!$feof(fd)) begin
            fields = $fscanf(fd, "%d %d %d %h %d %h\n", reset, rne_enable,
                             strobe_in, sample, expected_strobe, expected);
            if (fields != 6)
                $fatal(1, "Invalid vector at row %0d", row);
            #5;
            clk = 1;
            #1;
            if (result_strobe !== expected_strobe || result !== expected)
                $fatal(1, "Feedback mismatch at row %0d: %b/%h expected %b/%h",
                       row, result_strobe, result, expected_strobe, expected);
            #4;
            clk = 0;
            row = row + 1;
        end
        $display("RX_OUTPUT_ROUND_PASS rows=%0d", row);
        $finish;
    end
endmodule
